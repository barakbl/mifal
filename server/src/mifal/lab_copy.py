"""The Lab's clean copy (#1387, docs/lab.md "The bench"): for one old ticket, a fresh repo in a temporary folder that holds
the start commit and its history, and nothing later. The answer to an old ticket is in today's repo, so the copy must not be
able to see it.

How it is made: `git pack-objects --revs --stdout` in the real repo (it only reads) piped into `git index-pack --stdin` in a
fresh `git init`. That is an exact pack of what the start commit reaches: no clone, no fetch, no remote, no `alternates`, and
nothing written in the real repo. Every git call drops the inherited `GIT_*` variables (`GIT_ALTERNATE_OBJECT_DIRECTORIES`
would undo the isolation) and ignores the user's and the system's git config.

Layout of the temporary folder `<temp>/mifal-lab-XXXX/`: the mark `.mifal-lab-copy.json`, `repo/` (the agent's working
directory) and `step/` (where the replayed Planner writes `plan.md`: next to the copy, so the copy's git status stays clean).
The folder is removed when the job ends, also after a failure or a cancel. `clean_up` removes what a crash left behind, and
only folders the Lab made and marked."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from . import home as home_mod
from .lab_bench import PoolEntry
from .runtime.paths import issue_branch
from .service import pid_alive
from .vcs import git_safe

log = logging.getLogger(__name__)

PREFIX = "mifal-lab-"
MARK = ".mifal-lab-copy.json"
MADE_BY = "mifal-lab"


class CopyError(Exception):
    """The copy could not be made or did not pass its checks. It is removed before this reaches the caller."""


@dataclass(frozen=True)
class At:
    """A copy that is not for a pool entry (#1463): a commit and nothing else. With `ticket` 0 the branch is `explore`; an empty
    `merge_commit` leaves out only the check that a later commit is unknown (the caller then has no later commit to name)."""

    start_commit: str
    merge_commit: str = ""
    ticket: int = 0
    run: int = 0


@dataclass(frozen=True)
class Copy:
    root: Path  # the temporary folder (holds the mark)
    repo: Path  # the clean repo: the agent's working directory
    step: Path  # where the replayed step writes its files (plan.md)


_live: set[Path] = set()
_live_lock = threading.Lock()


def _env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_NO_REPLACE_OBJECTS="1", GIT_TERMINAL_PROMPT="0",
        GIT_AUTHOR_NAME="mifal-lab", GIT_AUTHOR_EMAIL="lab@mifal.invalid",
        GIT_COMMITTER_NAME="mifal-lab", GIT_COMMITTER_EMAIL="lab@mifal.invalid",
    )
    return env


def git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    """A git call with the Lab's environment. With `check`, a failure is a `CopyError` with git's own words."""
    p = git_safe.run(  # noqa: S603 - fixed git arguments
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=False, env=_env(), encoding="utf-8", errors="replace",
    )
    if check and p.returncode != 0:
        raise CopyError(f"git {args[0]} failed: {(p.stderr or p.stdout).strip().splitlines()[:1]}")
    return p


def _outside(path: Path, others: list[Path]) -> bool:
    p = path.resolve()
    return not any(p == o or o in p.parents or p in o.parents for o in others)


def _work_dir(source: Path, base: Path | None) -> Path:
    """The folder that will hold the temporary folder. It may not lie inside the source repo or the mifal home: Claude Code
    would load the real repo's `CLAUDE.md` and settings from a parent folder."""
    parent = Path(base) if base is not None else Path(tempfile.gettempdir())
    parent.mkdir(parents=True, exist_ok=True)
    guarded = [source.resolve(), home_mod.home_dir().resolve()]
    resolved = parent.resolve()
    if any(resolved == g or g in resolved.parents for g in guarded):
        raise CopyError(f"the folder for copies, {parent}, lies inside the repo or the mifal home")
    return parent


async def in_thread(fn: Callable[..., object], *args: object) -> object:
    """`fn(*args)` in a thread. A cancel waits for the thread to end before it is raised: nothing keeps writing to a folder that
    the caller is about to remove."""
    work = asyncio.ensure_future(asyncio.to_thread(fn, *args))
    try:
        return await asyncio.shield(work)
    except asyncio.CancelledError:
        await asyncio.wait({work})
        raise


def _make_dir(source: Path, entry: PoolEntry | At, base: Path | None) -> Path:
    parent = _work_dir(source, base)
    root = Path(tempfile.mkdtemp(prefix=PREFIX, dir=parent)).resolve()
    mark = {
        "made_by": MADE_BY, "pid": os.getpid(), "ticket": entry.ticket, "run": entry.run,
        "created": datetime.now(timezone.utc).isoformat(),
    }
    (root / MARK).write_text(json.dumps(mark), encoding="utf-8")
    return root


def _build(source: Path, entry: PoolEntry | At, root: Path) -> None:
    """Make `root/repo` and `root/step`, then check the copy. Raises `CopyError`."""
    repo, step = root / "repo", root / "step"
    repo.mkdir()
    step.mkdir()
    branch = issue_branch(entry.ticket) if entry.ticket else "explore"
    git(repo, "init", "--quiet", "--template=", "--initial-branch", branch)
    git(repo, "config", "core.logAllRefUpdates", "false")
    pack = git_safe.popen(  # noqa: S603
        ["git", "pack-objects", "--revs", "--stdout", "--quiet", "--no-use-bitmap-index"], cwd=source,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_env(),
    )
    index = git_safe.popen(  # noqa: S603
        ["git", "index-pack", "--stdin"], cwd=repo, stdin=pack.stdout, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_env(),
    )
    assert pack.stdin is not None and pack.stdout is not None  # noqa: S101
    try:
        pack.stdin.write(f"{entry.start_commit}\n".encode())
        pack.stdin.close()
        pack.stdout.close()  # index-pack owns the read end now
        _, pack_err = pack.communicate()
        _, index_err = index.communicate()
    except BaseException:
        pack.kill()
        index.kill()
        raise
    if pack.returncode != 0:
        raise CopyError(f"git pack-objects failed: {pack_err.decode(errors='replace').strip()[:200]}")
    if index.returncode != 0:
        raise CopyError(f"git index-pack failed: {index_err.decode(errors='replace').strip()[:200]}")
    git(repo, "update-ref", f"refs/heads/{branch}", entry.start_commit)
    git(repo, "reset", "--hard", "--quiet")
    verify(repo, entry)


def verify(repo: Path, entry: PoolEntry | At) -> None:
    """Raise `CopyError` unless the copy is what it should be: no shared objects, no remote, one ref, the start commit's
    history whole, and the merge commit unknown."""
    git_dir = repo / ".git"
    if (git_dir / "objects" / "info" / "alternates").exists():
        raise CopyError("the copy shares objects with another repo (alternates)")
    if git(repo, "remote").stdout.strip():
        raise CopyError("the copy has a remote")
    refs = git(repo, "for-each-ref", "--format=%(refname) %(objectname)").stdout.split("\n")
    refs = [r for r in refs if r]
    if len(refs) != 1 or not refs[0].endswith(f" {entry.start_commit}"):
        raise CopyError(f"the copy must hold exactly one ref at the start commit, not {refs}")
    if git(repo, "rev-list", "--objects", "--quiet", "HEAD", check=False).returncode != 0:
        raise CopyError("the history of the start commit is not whole in the copy")
    if entry.merge_commit and git(repo, "cat-file", "-e", f"{entry.merge_commit}^{{commit}}", check=False).returncode == 0:
        raise CopyError("the merge commit is in the copy")


def _remove(root: Path) -> None:
    def fix(func, path, _exc):  # a read-only entry: make it writable and try again
        os.chmod(path, 0o700)
        func(path)

    try:
        shutil.rmtree(root, onerror=fix)
    except OSError as exc:
        log.warning("could not remove the Lab's copy %s: %s", root, exc)
    if root.exists():
        log.warning("the Lab's copy %s is still there after its removal", root)
    with _live_lock:
        _live.discard(root)


@contextlib.asynccontextmanager
async def clean_copy(source: Path, entry: PoolEntry | At, *, base: Path | None = None) -> AsyncIterator[Copy]:
    """A clean copy of `source` at `entry.start_commit`, removed when the block ends: after success, an exception and a
    cancel (also one that comes while the copy is being made)."""
    root = _make_dir(Path(source), entry, base)
    with _live_lock:
        _live.add(root)
    try:
        await in_thread(_build, Path(source), entry, root)  # the git work runs in a thread: it ends before the folder goes
        yield Copy(root=root, repo=root / "repo", step=root / "step")
    finally:
        await in_thread(_remove, root)


def _mark_of(path: Path) -> dict | None:
    try:
        mark = json.loads((path / MARK).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return mark if isinstance(mark, dict) and mark.get("made_by") == MADE_BY and isinstance(mark.get("pid"), int) else None


def clean_up(base: Path | None = None) -> list[Path]:
    """Remove the copies a crash left behind; returns what was removed. Only a real folder (not a link) with the Lab's
    prefix, owned by this user, with a valid mark, whose process is gone (or is this one and holds no live copy). Everything
    else stays."""
    parent = Path(base) if base is not None else Path(tempfile.gettempdir())
    removed: list[Path] = []
    try:
        names = sorted(os.listdir(parent))
    except OSError:
        return removed
    for name in names:
        path = parent / name
        try:
            st = path.lstat()
        except OSError:
            continue
        if not name.startswith(PREFIX) or path.is_symlink() or not path.is_dir() or st.st_uid != os.getuid():
            continue
        mark = _mark_of(path)
        if mark is None:
            continue
        with _live_lock:
            mine = path.resolve() in _live
        pid = mark["pid"]
        if mine or (pid != os.getpid() and pid_alive(pid)):
            continue
        _remove(path)
        if not path.exists():
            removed.append(path)
    return removed


def _forms(ticket: int, tail: str) -> re.Pattern[str]:
    """`.mifal/runtime/<ticket>/<tail>` with or without a path in front of it (the real root, its resolved form, an older
    root)."""
    return re.compile(rf"(?:/[^\s\"'`<>()\[\]{{}}]*?)?\.mifal/runtime/{ticket}/{tail}(?![\w-])")


def replay_prompt(
    text: str, *, ticket: int, run: int, step_id: str, project_root: Path, copy: Path, step_dir: Path,
) -> str:
    """The Planner's saved prompt as it was, brain notes included, with the paths of the old worktree replaced by the clean
    copy and the old step folder by `step_dir`. Raises `CopyError` when an old worktree path of this ticket is left."""
    out = text
    for form in sorted({str(project_root), str(project_root.resolve())}, key=len, reverse=True):  # exact, spaces included
        base = f"{form}/.mifal/runtime/{ticket}"
        for old, new in ((f"{base}/runs/{run}/steps/{step_id}", str(step_dir)), (f"{base}/worktree", str(copy))):
            out = re.sub(re.escape(old) + r"(?![\w-])", lambda _m, n=new: n, out)
    out = _forms(ticket, rf"runs/{run}/steps/{re.escape(step_id)}").sub(lambda _m: str(step_dir), out)
    out = _forms(ticket, "worktree").sub(lambda _m: str(copy), out)
    for form in sorted({str(project_root), str(project_root.resolve())}, key=len, reverse=True):
        left = f"{form}/.mifal/runtime/{ticket}/worktree"
        if left in out:
            raise CopyError(f"an old worktree path is left in the prompt: {left}")
    if _forms(ticket, "worktree").search(out):
        raise CopyError(f"an old worktree path of ticket {ticket} is left in the prompt")
    return out
