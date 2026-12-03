"""The brain: a local markdown vault (its own git repo) every run learns into (docs/brain.md).

Raw entries are written once and never edited; the librarian compiles them into notes on one pending branch in a
git worktree of the vault; the user approves per note (a partial merge); agents read merged notes only.
Tests MUST set MIFAL_BRAIN_DIR to a temporary folder: under pytest this module refuses any other location.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import threading
from pathlib import Path
from urllib.parse import quote

import yaml
from mifal import yamlio

from .schemas import (
    BrainApproveRequest,
    BrainPending,
    BrainPendingNote,
    BrainRawEntry,
    RepoProfile,
)
from .util import utc_now_iso

ENV_DIR = "MIFAL_BRAIN_DIR"
MAIN = "main"
PENDING = "pending"
HUB_MAX_WORDS = 1500
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
RAW_KINDS = {"run": "runs", "session": "sessions", "feedback": "feedback", "inbox": "inbox", "memory": "memory"}
_VAULT_IGNORE = "raw/\n.index.db\n.index.db-*\n.pending/\n"
_FM_RE = re.compile(r"\A---\n(.*?)\n---\n?", re.DOTALL)

BRAIN_MD = """# Brain conventions

This vault is compiled by the mifal librarian from raw sources (`raw/`, never edited). Open it in Obsidian.

## Layout
- `index.md`: every note as `[[link]]`, its type and a one-line summary.
- `log.md`: what changed, when, why (newest last).
- `topics/<topic>.md`: knowledge shared across repos.
- `repos/<owner>/<name>/_hub.md`: the briefing agents read first. At most ~1,500 words.
- `repos/<owner>/<name>/how-to-run.md`: generated from the repo profile; do not edit.
- `repos/<owner>/<name>/{gotchas,conventions,decisions}/`: one fact per note.

## Notes
Every note starts with frontmatter: `type` (hub, how-to-run, gotcha, convention, decision, topic, note), `repos`
(owner/name list), `sources` (raw entry ids it was compiled from), `verified` (date), `updated` (date), `team`
(true = may be promoted to the repo's CLAUDE.md), `paths` (globs of the code the note applies to; leave out for a general note). Also `why` and `solves`: one or two plain sentences each for a
human reviewer, with no internal jargon (no run ids, "raw entry", "frontmatter"). `why` says what went wrong or was
confusing that led to the note. `solves` says what the note prevents or fixes for the reader. Link notes with `[[wikilinks]]` (the file name without `.md`).
Never write secrets or values of environment variables.
"""


class BrainError(RuntimeError):
    pass


_locks: dict[str, threading.RLock] = {}
_locks_guard = threading.Lock()


def lock_for(path: Path) -> threading.RLock:
    key = str(path.resolve())
    with _locks_guard:
        return _locks.setdefault(key, threading.RLock())


def brain_dir(setting: str = "", home: Path | None = None) -> Path:
    """$MIFAL_BRAIN_DIR, else the `brain_dir` setting, else <mifal home>/brain (not created)."""
    for value in (os.environ.get(ENV_DIR), setting):
        if value:
            return Path(value).expanduser()
    from .home import home_dir

    return (home or home_dir()) / "brain"


def _guard(path: Path) -> None:
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        return
    tmp = Path(tempfile.gettempdir()).resolve()
    resolved = path.resolve()
    if not os.environ.get(ENV_DIR) or not (resolved == tmp or tmp in resolved.parents):
        raise RuntimeError(f"refusing to write the brain under pytest outside a temporary folder ({ENV_DIR}): {path}")


def split_frontmatter(text: str) -> tuple[dict, str]:
    m = _FM_RE.match(text)
    if not m:
        return {}, text
    try:
        data = yamlio.load(m.group(1))
    except yaml.YAMLError:
        return {}, text[m.end():]
    return (data if isinstance(data, dict) else {}), text[m.end():]


def make_note(meta: dict, body: str) -> str:
    return "---\n" + yamlio.dump(meta, sort_keys=False, allow_unicode=True).strip() + "\n---\n\n" + body.strip() + "\n"


def slug(text: str, limit: int = 60) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:limit].strip("-") or "note"


def repo_slug(repo: str) -> str:
    return repo.replace("/", "-")


def _explain(value: object) -> str:
    """A frontmatter explanation as one short line of text ("" when missing or not text)."""
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split())
    return text if len(text) <= 400 else text[:399].rstrip() + "…"


def _evidence_list(value: object) -> list[str]:
    """Frontmatter evidence as short one-line strings (at most 10)."""
    if not isinstance(value, list):
        return []
    return [_explain(v)[:300] for v in value if isinstance(v, str) and v.strip()][:10]


def _runs_of(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


#: `(vault path, repo)` -> (key, (pending, waiting)); see `Vault.counts`
_COUNTS_CACHE: dict[tuple[str, str | None], tuple[tuple[object, ...], tuple[int, int]]] = {}


def _split_patch(patch: str) -> dict[str, str]:
    """A `git diff` split per file, keyed by path. Only plain `a/<path> b/<path>` headers are keyed (a quoted or
    renamed path is read with its own `git diff`)."""
    out: dict[str, str] = {}
    for chunk in re.split(r"(?m)^(?=diff --git )", patch):
        m = re.match(r"diff --git a/(.+) b/\1\n", chunk)
        if m:
            out[m.group(1)] = chunk
    return out


class Vault:
    """The brain folder. Every mutating method takes the vault's lock and refuses a non-temporary folder in tests."""

    def __init__(self, path: Path) -> None:
        self.path = path.expanduser()
        self.lock = lock_for(self.path)
        self.git_calls = 0  # the `git` processes this Vault started (issue #257)
        self._has_head = False  # `ensure` saw a commit here: a vault never loses its first commit

    # ---- git ---------------------------------------------------------------------------------

    def git(self, *args: str, cwd: Path | None = None, check: bool = True) -> str:
        self.git_calls += 1
        env = {
            **os.environ, "GIT_AUTHOR_NAME": "mifal librarian", "GIT_AUTHOR_EMAIL": "mifal@localhost",
            "GIT_COMMITTER_NAME": "mifal librarian", "GIT_COMMITTER_EMAIL": "mifal@localhost",
        }
        proc = subprocess.run(
            ["git", *args], cwd=cwd or self.path, capture_output=True, text=True, env=env, timeout=120, check=False,
        )
        if check and proc.returncode != 0:
            raise BrainError(f"git {' '.join(args)} failed: {(proc.stderr or proc.stdout).strip()[:400]}")
        return proc.stdout

    def _commit_all(self, message: str, cwd: Path | None = None) -> bool:
        self.git("add", "-A", cwd=cwd)
        if not self.git("status", "--porcelain", cwd=cwd).strip():
            return False
        self.git("commit", "-q", "-m", message, cwd=cwd)
        return True

    # ---- setup -------------------------------------------------------------------------------

    def ensure(self) -> Vault:
        """Create the vault (git init, BRAIN.md, index.md, log.md); idempotent."""
        with self.lock:
            _guard(self.path)
            self.path.mkdir(parents=True, exist_ok=True)
            if not (self.path / ".git").exists():
                self.git("init", "-q", "-b", MAIN)
            for name, text in (
                (".gitignore", _VAULT_IGNORE), ("BRAIN.md", BRAIN_MD),
                ("index.md", "# Index\n\nEvery note: `[[link]]`, type, one-line summary.\n"),
                ("log.md", "# Log\n\nWhat changed, when, why (newest last).\n"),
            ):
                if not (self.path / name).exists():
                    (self.path / name).write_text(text, encoding="utf-8")
            for d in ("raw/runs", "raw/sessions", "raw/feedback", "topics", "repos"):
                (self.path / d).mkdir(parents=True, exist_ok=True)
            if not self._has_head and not self.git("rev-parse", "--verify", "-q", "HEAD", check=False).strip():
                self._commit_all("Initialize the brain")
            self._has_head = True
            return self

    def repo_dir(self, repo: str) -> Path:
        if not REPO_RE.match(repo) or ".." in repo:
            raise BrainError(f"invalid repo {repo!r}")
        return self.path / "repos" / repo

    def read_scope(self, repo: str) -> list[Path]:
        """The read-only paths an agent working in `repo` may read (docs/brain.md §6)."""
        return [self.repo_dir(repo), self.path / "topics", self.path / "index.md"]

    def obsidian_url(self, rel: str) -> str:
        return "obsidian://open?path=" + quote(str(self.path / rel), safe="")

    # ---- raw entries -------------------------------------------------------------------------

    def write_raw(
        self, kind: str, title: str, body: str, *, repo: str | None = None, stem: str | None = None, redactor=None,
    ) -> BrainRawEntry:
        """Write one raw entry (never overwriting). Values of allowed env vars are redacted by `redactor`."""
        if kind not in RAW_KINDS:
            raise BrainError(f"unknown raw kind {kind!r}")
        with self.lock:
            self.ensure()
            red = redactor.text if redactor is not None else (lambda s: s)
            folder = self.path / "raw" / RAW_KINDS[kind]
            folder.mkdir(parents=True, exist_ok=True)
            base = slug(stem or f"{utc_now_iso()[:10]}-{repo_slug(repo or 'global')}-{title}", 100)
            n, name = 1, base
            while True:
                try:
                    with (folder / f"{name}.md").open("x", encoding="utf-8") as fh:
                        created = utc_now_iso()
                        meta = {"kind": kind, "repo": repo, "created": created, "title": red(title)[:200]}
                        fh.write(make_note(meta, red(body)))
                    break
                except FileExistsError:
                    n += 1
                    name = f"{base}-{n}"
            return BrainRawEntry(
                id=f"{RAW_KINDS[kind]}/{name}", kind=kind, repo=repo, created_at=created, title=red(title)[:200],
                body_md=red(body),
            )

    def read_raw(self, raw_id: str) -> BrainRawEntry | None:
        if ".." in raw_id or raw_id.startswith("/"):
            return None
        try:
            text = (self.path / "raw" / f"{raw_id}.md").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        meta, body = split_frontmatter(text)
        kind = next((k for k, v in RAW_KINDS.items() if raw_id.startswith(v + "/")), "run")
        return BrainRawEntry(
            id=raw_id, kind=kind, repo=meta.get("repo"), created_at=str(meta.get("created") or ""),  # type: ignore[arg-type]
            title=str(meta.get("title") or ""), body_md=body.strip(),
        )

    def list_raw(self) -> list[BrainRawEntry]:
        out: list[BrainRawEntry] = []
        raw = self.path / "raw"
        for p in sorted(raw.glob("*/*.md")) if raw.is_dir() else []:
            entry = self.read_raw(f"{p.parent.name}/{p.stem}")
            if entry is not None:
                out.append(entry)
        return out

    def _ingested_path(self) -> Path:
        return self.path / "raw" / ".ingested.json"

    def ingested(self) -> set[str]:
        try:
            return set(json.loads(self._ingested_path().read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return set()

    def mark_ingested(self, ids: list[str]) -> None:
        with self.lock:
            _guard(self.path)
            done = sorted(self.ingested() | set(ids))
            self._ingested_path().write_text(json.dumps(done), encoding="utf-8")

    def waiting(self, repo: str | None = None, kinds: tuple[str, ...] | None = None) -> list[BrainRawEntry]:
        """Raw entries the librarian has not compiled yet (optionally one repo / some kinds)."""
        done = self.ingested()
        return [
            e for e in self.list_raw()
            if e.id not in done and (repo is None or e.repo == repo) and (kinds is None or e.kind in kinds)
        ]

    def repos_waiting(self) -> list[str]:
        return sorted({e.repo for e in self.waiting() if e.repo})

    # ---- notes -------------------------------------------------------------------------------

    def read_note(self, rel: str) -> str:
        try:
            return (self.path / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def write_main(self, rel: str, text: str, message: str) -> bool:
        """Write and commit one generated file on the merged branch (how-to-run.md). False when unchanged."""
        with self.lock:
            self.ensure()
            self._ensure_main()
            target = self.path / rel
            if target.exists() and target.read_text(encoding="utf-8") == text:
                return False
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            self.git("add", "--", rel)
            self.git("commit", "-q", "-m", message)
            return True

    def _ensure_main(self) -> None:
        if self.git("rev-parse", "--abbrev-ref", "HEAD").strip() != MAIN:
            self.git("checkout", "-q", MAIN)

    def sync_how_to_run(self, repo: str, profile: RepoProfile | None) -> bool:
        if profile is None:
            return False
        changed = self.write_main(
            f"repos/{repo}/how-to-run.md", render_how_to_run(repo, profile), f"how-to-run: {repo} (profile change)"
        )
        if changed:
            from . import brain_index

            brain_index.rebuild(self)
        return changed

    # ---- pending branch ----------------------------------------------------------------------

    @property
    def worktree(self) -> Path:
        return self.path / ".pending" / "wt"

    def has_pending(self) -> bool:
        return bool(self.git("branch", "--list", PENDING).strip())

    def ensure_pending(self) -> Path:
        """The vault worktree on the pending branch (created from main, or brought up to date with main)."""
        with self.lock:
            self.ensure()
            self._ensure_main()
            wt = self.worktree
            if not self.has_pending():
                self.git("branch", PENDING, MAIN)
            if not (wt / ".git").exists():
                self.git("worktree", "prune")
                wt.parent.mkdir(parents=True, exist_ok=True)
                self.git("worktree", "add", "-q", str(wt), PENDING)
            else:
                self.git("merge", "-q", "--no-edit", MAIN, cwd=wt, check=False)
            return wt

    @property
    def run_lock_path(self) -> Path:
        """The file every librarian run holds an exclusive flock on: the pending worktree is one for the whole vault,
        shared by every repo and every mifal process that uses this vault."""
        return self.path / ".pending" / "run.lock"

    def try_run_lock(self) -> int | None:
        """Take the vault's run lock without waiting: the open fd (release with `release_run_lock`), else None."""
        import fcntl

        self.run_lock_path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.run_lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            return None
        return fd

    @staticmethod
    def release_run_lock(fd: int) -> None:
        os.close(fd)  # closing the fd drops the flock

    def commit_pending(self, message: str) -> bool:
        with self.lock:
            _guard(self.path)
            if not (self.worktree / ".git").is_file():
                # without it `git -C <wt>` walks up to the vault's own repo, where .pending/ is ignored: the commit
                # would silently find nothing and the notes would be lost
                raise BrainError(f"The pending worktree at {self.worktree} is gone (removed while the librarian ran)")
            return self._commit_all(message, cwd=self.worktree)

    def discard_pending(self) -> None:
        with self.lock:
            _guard(self.path)
            if self.worktree.exists():
                self.git("worktree", "remove", "--force", str(self.worktree), check=False)
            self.git("worktree", "prune", check=False)
            if self.has_pending():
                self.git("branch", "-D", PENDING, check=False)

    def has_notes(self, repo: str) -> bool:
        """Does the merged vault hold a note of `repo` besides the generated how-to-run.md?"""
        folder = self.path / "repos" / repo
        return folder.is_dir() and any(p.name != "how-to-run.md" for p in folder.rglob("*.md"))

    def pending_count(self, repo: str | None = None) -> int:
        """How many notes wait for approval (only those under `repo`'s folder when given): the nav badge."""
        with self.lock:
            if not (self.path / ".git").exists() or not self.has_pending():
                return 0
            names = self.git("diff", "--name-only", "--no-renames", f"{MAIN}...{PENDING}", check=False).splitlines()
            prefix = f"repos/{repo}/" if repo else ""
            return sum(1 for n in names if n.endswith(".md") and n not in SHARED_FILES and n.startswith(prefix))

    def _ref_sha(self, branch: str) -> str | None:
        """The commit a branch points at, read from `.git` (no subprocess); None when there is no such branch."""
        gitdir = self.path / ".git"
        if not gitdir.is_dir():
            out = self.git("rev-parse", "--verify", "-q", f"refs/heads/{branch}", check=False).strip()
            return out or None
        ref = f"refs/heads/{branch}"
        try:
            return (gitdir / ref).read_text(encoding="utf-8").strip() or None
        except OSError:
            pass
        try:
            for line in (gitdir / "packed-refs").read_text(encoding="utf-8").splitlines():
                sha, _, name = line.partition(" ")
                if name == ref:
                    return sha
        except OSError:
            pass
        return None

    def _counts_key(self) -> tuple[object, ...]:
        """What the counts depend on: both branch tips (the diff is `main...pending`), the raw entries and the
        ingested list. Raw entries are write-once (`write_raw`), so a changed file set changes the mtime of its
        `raw/<kind>/` folder; an in-place edit would not, and is not a thing mifal does."""
        raw = self.path / "raw"
        stamps: list[tuple[str, int]] = []
        try:
            with os.scandir(raw) as it:
                for e in it:
                    if e.is_dir():
                        stamps.append((e.name, e.stat().st_mtime_ns))
        except OSError:
            pass
        try:
            st = self._ingested_path().stat()
            ingested: tuple[int, int] | None = (st.st_mtime_ns, st.st_size)
        except OSError:
            ingested = None
        return (self._ref_sha(MAIN), self._ref_sha(PENDING), tuple(sorted(stamps)), ingested)

    def counts(self, repo: str | None = None) -> tuple[int, int]:
        """`(pending, waiting)` for the nav badge, cached per vault and repo. The key is the state of the files
        the numbers come from, so a change shows at once and nothing expires on a timer."""
        key = self._counts_key()
        slot = (str(self.path), repo)
        hit = _COUNTS_CACHE.get(slot)
        if hit is not None and hit[0] == key:
            return hit[1]
        value = (self.pending_count(repo), len(self.waiting(repo)))
        if len(_COUNTS_CACHE) > 256:
            _COUNTS_CACHE.clear()
        _COUNTS_CACHE[slot] = (key, value)
        return value

    def pending(self, repo: str | None = None) -> BrainPending:
        """The per-note diff of the pending branch against the merged vault (only `repo`'s notes and the shared files
        when `repo` is given: another repo's pending notes are not this page's to decide)."""
        with self.lock:
            if not (self.path / ".git").exists() or not self.has_pending():
                return BrainPending()
            rng = f"{MAIN}...{PENDING}"
            names = self.git("diff", "--name-status", "--no-renames", rng)
            patches = _split_patch(self.git("diff", "--no-renames", rng))  # one process for every note's diff
            notes: list[BrainPendingNote] = []
            for line in names.splitlines():
                status, _, rel = line.partition("\t")
                if not rel.endswith(".md") or rel in SHARED_FILES or not in_scope(rel, repo):
                    continue
                change = {"A": "added", "D": "deleted"}.get(status[:1], "modified")
                body = "" if change == "deleted" else self.git("show", f"{PENDING}:{rel}", check=False)
                meta, text = split_frontmatter(body)
                title = _title_of(text, rel)
                notes.append(BrainPendingNote(
                    id=rel[:-3], path=rel, change=change, title=title, type=str(meta.get("type") or "note"),  # type: ignore[arg-type]
                    kind=_explain(meta.get("kind"))[:20],
                    team=bool(meta.get("team")), why=_explain(meta.get("why")), solves=_explain(meta.get("solves")),
                    trigger=_explain(meta.get("trigger"))[:20], evidence=_evidence_list(meta.get("evidence")),
                    runs=_runs_of(meta.get("runs")),
                    diff=(patches[rel] if rel in patches else self.git("diff", rng, "--", rel))[:60_000], body_md=body[:60_000],
                ))
            notes.sort(key=lambda n: (n.type != "hub", n.path))
            if not notes:
                return BrainPending()
            created = self.git("log", "-1", "--format=%cI", PENDING).strip() or None
            return BrainPending(branch=PENDING, base=MAIN, notes=notes, created_at=created)

    # ---- approval ----------------------------------------------------------------------------

    def approve(self, req: BrainApproveRequest, repo: str | None = None) -> list[str]:
        """Merge the pending branch minus the unticked notes. Reasons go to raw/feedback/. Returns merged note ids.

        With `repo`, only that repo's notes and the shared files are decided; the other repos' pending notes are kept
        on a fresh pending branch."""
        with self.lock:
            _guard(self.path)
            if not self.has_pending():
                raise BrainError("nothing is pending")
            full = self.pending()
            mine = {n.id for n in self.pending(repo).notes}
            if not mine:
                raise BrainError("nothing is pending")
            accepted = set(req.accepted) & mine
            rejected = [n for n in full.notes if n.id not in accepted]  # unticked, and other repos' (carried over below)
            keep = [n.path for n in rejected if n.id not in mine]
            if not self.worktree.exists():  # branch without a worktree: check it out temporarily
                self.ensure_pending()
            tip = self.git("rev-parse", PENDING).strip()
            base = self.git("merge-base", MAIN, PENDING).strip()
            for n in rejected:
                if n.change == "added":
                    self.git("rm", "-q", "-f", "--", n.path, cwd=self.worktree, check=False)
                else:
                    self.git("checkout", base, "--", n.path, cwd=self.worktree)
            self._commit_all("Drop notes the user did not approve", cwd=self.worktree)
            merged = [n.id for n in full.notes if n.id in accepted]
            self._ensure_main()
            if accepted:
                self.git("merge", "-q", "--no-ff", "-m", f"Approve {len(merged)} note(s)", PENDING)
            self.discard_pending()
            if keep:  # other repos' pending notes go back onto a fresh pending branch
                wt = self.ensure_pending()
                for rel in keep:
                    if self.git("ls-tree", "--name-only", tip, "--", rel, check=False).strip():
                        self.git("checkout", tip, "--", rel, cwd=wt)
                    else:  # the pending change was a deletion
                        self.git("rm", "-q", "-f", "--", rel, cwd=wt, check=False)
                self._commit_all("Keep the other repos' pending notes", cwd=wt)
            for n in rejected:
                reason = req.reasons.get(n.id, "").strip()
                if reason and n.id in mine:
                    self.write_raw(
                        "feedback", f"Rejected {n.title}", f"The note `{n.path}` was rejected.\n\nReason: {reason}",
                        repo=_repo_of_path(n.path), stem=f"{utc_now_iso()[:10]}-rejected-{n.id}",
                    )
            from . import brain_index

            brain_index.rebuild(self)
            return merged

    def reject(self, reasons: dict[str, str] | None = None, repo: str | None = None) -> None:
        """Discard the pending notes (of `repo`); reasons are still saved to raw/feedback/."""
        try:
            self.approve(BrainApproveRequest(accepted=[], reasons=reasons or {}), repo)
        except BrainError:  # nothing pending: nothing to discard
            return


#: top-level files every librarian run touches: never reviewed one by one, they merge with the approved notes
SHARED_FILES = frozenset({"index.md", "log.md", "BRAIN.md"})


NOTE_FOLDERS = ("gotchas", "conventions", "decisions")


def allowed_librarian_path(rel: str, repo: str) -> bool:
    """May the librarian write `rel` (docs/brain.md §4)? `repos/<repo>/{gotchas,conventions,decisions}/*.md`, the
    repo's `_hub.md`, `topics/*.md` and the shared files; nothing else."""
    if rel in SHARED_FILES or rel == f"repos/{repo}/_hub.md":
        return True
    if not rel.endswith(".md"):
        return False
    parts = rel.split("/")
    if parts[0] == "topics":
        return len(parts) >= 2
    prefix = f"repos/{repo}/"
    if rel.startswith(prefix):
        rest = rel[len(prefix):].split("/")
        return len(rest) >= 2 and rest[0] in NOTE_FOLDERS
    return False


def _changed_files(vault: "Vault", wt: Path) -> list[tuple[str, str]]:
    """[(status, path)] of the files changed in the pending worktree (new files listed one by one)."""
    out: list[tuple[str, str]] = []
    for line in vault.git("-c", "core.quotepath=false", "status", "--porcelain", "-uall", cwd=wt, check=False).splitlines():
        if len(line) < 4:
            continue
        status, path = line[:2].strip(), line[3:].strip().strip('"')
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        out.append((status, path))
    return out


def stray_notes(vault: "Vault", wt: Path, repo: str) -> list[str]:
    """Files the librarian added or changed outside the layout it may write to (see allowed_librarian_path).
    `raw/` is the runtime's own and never counted."""
    return sorted(
        path for status, path in _changed_files(vault, wt)
        if status != "D" and not path.startswith("raw/") and not allowed_librarian_path(path, repo)
    )


NOTE_TRIGGERS = ("failure", "repair", "answer", "observation")
NOTE_KINDS = ("decision", "convention", "architecture", "environment", "flaky-test", "test-howto")


_KIND_REQUIRED_RE = re.compile(r"^repos/[^/]+/[^/]+/(gotchas|conventions|decisions)/[^/]+\.md$")


def invalid_frontmatter(vault: "Vault", wt: Path, repo: str) -> list[str]:
    """One problem line per note the librarian added or changed whose `trigger` is not one of the four values or
    whose `kind` is not one of the six (free text in either is refused). A note under gotchas/, conventions/ or
    decisions/ must have a `kind`."""
    problems: list[str] = []
    for status, path in _changed_files(vault, wt):
        if status == "D" or not path.endswith(".md") or path.startswith("raw/") or not allowed_librarian_path(path, repo):
            continue
        try:
            meta, _ = split_frontmatter((wt / path).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        trigger, kind = meta.get("trigger"), meta.get("kind")
        if trigger is not None and str(trigger).strip() not in NOTE_TRIGGERS:
            problems.append(f"{path}: `trigger` must be exactly one of {', '.join(NOTE_TRIGGERS)} (got {str(trigger)[:60]!r})")
        if kind is None and _KIND_REQUIRED_RE.match(path):
            problems.append(f"{path}: `kind` is missing; set it to exactly one of {', '.join(NOTE_KINDS)}")
        if kind is not None and str(kind).strip() not in NOTE_KINDS:
            problems.append(f"{path}: `kind` must be exactly one of {', '.join(NOTE_KINDS)} (got {str(kind)[:60]!r})")
    return problems


def revert_files(vault: "Vault", wt: Path, paths: list[str]) -> None:
    """Undo the librarian's changes to `paths` (delete the new ones, restore the changed ones)."""
    changed = {path: status for status, path in _changed_files(vault, wt)}
    for path in paths:
        if changed.get(path) == "??":
            (wt / path).unlink(missing_ok=True)
        elif path in changed:
            vault.git("checkout", "HEAD", "--", path, cwd=wt, check=False)


def remove_strays(vault: "Vault", wt: Path, repo: str) -> list[str]:
    """Undo the stray files (delete the new ones, restore the changed ones) so they are never committed."""
    removed: list[str] = []
    for status, path in _changed_files(vault, wt):
        if status == "D" or path.startswith("raw/") or allowed_librarian_path(path, repo):
            continue
        if status == "??":
            (wt / path).unlink(missing_ok=True)
        else:
            vault.git("checkout", "HEAD", "--", path, cwd=wt, check=False)
        removed.append(path)
    return removed


def in_scope(rel: str, repo: str | None) -> bool:
    """Is a vault file part of `repo`'s review? Its own folder and the shared files; everything when `repo` is None."""
    if repo is None:
        return True
    return rel.startswith(f"repos/{repo}/") or not rel.startswith("repos/")


def _repo_of_path(rel: str) -> str | None:
    parts = rel.split("/")
    return f"{parts[1]}/{parts[2]}" if len(parts) > 3 and parts[0] == "repos" else None


def _title_of(text: str, rel: str) -> str:
    for line in text.splitlines():
        if line.startswith("#"):
            return line.lstrip("# ").strip()[:120] or rel
    return Path(rel).stem


def word_count(text: str) -> int:
    return len(text.split())


def truncate_words(text: str, limit: int = HUB_MAX_WORDS) -> str:
    """Cut text to `limit` words, keeping line breaks of what stays."""
    out, count = [], 0
    for line in text.splitlines():
        n = len(line.split())
        if count + n > limit:
            break
        out.append(line)
        count += n
    return "\n".join(out) + "\n"


def render_how_to_run(repo: str, profile: RepoProfile) -> str:
    """how-to-run.md: generated from profile.json, read-only (names of env vars only, never values)."""
    meta = {"type": "how-to-run", "repos": [repo], "sources": [], "verified": (profile.verified_at or "")[:10] or None,
            "updated": utc_now_iso()[:10], "team": False, "generated": True}
    lines = [f"# How to run {repo}", "", "Generated from the repo profile. Do not edit; it is rewritten when the profile changes.", ""]
    if profile.install:
        lines += ["## Install", f"- `{profile.install.command}` ({profile.install.status})", ""]
    if profile.commands:
        lines.append("## Checks")
        lines += [f"- **{k}**: `{c.command}` ({c.status})" for k, c in sorted(profile.commands.items())]
        lines.append("")
    if profile.env:
        lines.append("## Environment variables (names only)")
        lines += [f"- `{e.name}`{' (secret)' if e.secret else ''}: {e.purpose}".rstrip(": ") for e in profile.env]
        lines.append("")
    if profile.setup_files:
        lines += ["## Setup files", *[f"- `{f}`" for f in profile.setup_files], ""]
    return make_note(meta, "\n".join(lines))


def hub_for_repo(vault: Vault, repo: str) -> str:
    """The merged `_hub.md` of a repo ("" when none), capped at HUB_MAX_WORDS. Never raises."""
    try:
        text = (vault.repo_dir(repo) / "_hub.md").read_text(encoding="utf-8", errors="replace")
    except (OSError, BrainError):
        return ""
    _, body = split_frontmatter(text)
    return truncate_words(body, HUB_MAX_WORDS).strip()


def claim(marker: Path, key: str, interval_s: float, now: float | None = None) -> bool:
    """De-dup for automatic brain jobs (like `Runtime.maybe_reverify`): True (and recorded) unless `key` ran in the
    last `interval_s` seconds. `marker` is a small JSON file {key: epoch}."""
    import time

    now = time.time() if now is None else now
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
        data = data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        data = {}
    last = data.get(key)
    if isinstance(last, (int, float)) and now - last < interval_s:
        return False
    data[key] = now
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass
    return True
