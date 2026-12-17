"""Sandboxed folder browsing for the "Add repo" dialog (#1018): list folders, create one, judge one.

Everything is confined to the user's home folder: a path is resolved (symlinks followed) before it is checked, so a
link that points outside `~` is refused like any other outside path. Error messages never hold the absolute home
path: they say `~/...` or nothing at all, and never an OS error text.
"""

from __future__ import annotations

import errno
import os
from pathlib import Path

from .db import RepoRow
from .home import Home, get_last_repo, load_global_settings
from .hub import COMPLETE_SCAN_MAX, _git
from .schemas import (
    Crumb, FolderEntry, FolderListing, FolderRef, FolderVerdict, MkdirResult, Shortcut,
)
from .vcs.git import parse_github_remote

NAME_MAX = 255
IGNORED_FILES = {".DS_Store"}  # does not make a folder "not empty"


class FsError(Exception):
    """An error with an HTTP status and a stable `reason`; the message is safe to show (no absolute home path)."""

    def __init__(self, status: int, reason: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.reason = reason
        self.message = message


def _home() -> Path:
    return Path.home().resolve()


def display(path: Path) -> str:
    """`~/dev/x` for a path under home, else the path itself (only used for paths already checked)."""
    home = _home()
    if path == home:
        return "~"
    if home in path.parents:
        return "~/" + path.relative_to(home).as_posix()
    return str(path)


def resolve_in_home(raw: str) -> Path:
    """The resolved absolute path for `raw` (`~` expanded, empty = home), or `FsError(403, outside_home)`."""
    home = _home()
    text = raw.strip()
    if "\x00" in text:
        raise FsError(403, "outside_home", "That folder is outside your home folder")
    try:
        path = Path(text).expanduser() if text else home
        if not path.is_absolute():
            path = home / path
        resolved = path.resolve()
    except (OSError, RuntimeError, ValueError):
        raise FsError(403, "outside_home", "That folder is outside your home folder") from None
    if resolved != home and home not in resolved.parents:
        raise FsError(403, "outside_home", "That folder is outside your home folder")
    return resolved


def _require_dir(path: Path) -> None:
    try:
        if not path.is_dir():
            raise FsError(404, "not_found", f"{display(path)} is not a folder or does not exist")
    except OSError:
        raise FsError(403, "unreadable", f"{display(path)} can't be read") from None


def _origin(root: Path) -> str | None:
    url = _git(root, "remote", "get-url", "origin")
    return parse_github_remote(url) if url else None


def _rows_by_path(rows: list[RepoRow]) -> dict[Path, RepoRow]:
    out: dict[Path, RepoRow] = {}
    for r in rows:
        try:
            out[Path(r.path).resolve()] = r
        except (OSError, RuntimeError):
            continue
    return out


def _shortcuts(home: Home, rows: list[RepoRow]) -> list[Shortcut]:
    root = _home()
    out = [Shortcut(label="Home", path=str(root), kind="home")]
    seen = {root}

    def inside(p: Path) -> bool:
        return p == root or root in p.parents

    last_id = get_last_repo(home)
    by_path = _rows_by_path(rows)
    for p, r in by_path.items():
        if r.id == last_id and inside(p) and p not in seen and p.is_dir():
            out.append(Shortcut(label=r.name, path=str(p), kind="last_repo"))
            seen.add(p)
    last_parent = load_global_settings(home).add_repo_parent
    if last_parent:
        try:
            lp = resolve_in_home(last_parent)
        except FsError:
            lp = None
        if lp is not None and lp not in seen and lp.is_dir():
            out.append(Shortcut(label=display(lp), path=str(lp), kind="last_parent"))
            seen.add(lp)
    for p in by_path:
        parent = p.parent
        if inside(parent) and parent not in seen and parent.is_dir():
            out.append(Shortcut(label=display(parent), path=str(parent), kind="repo_parent"))
            seen.add(parent)
    return out


def browse(home: Home, rows: list[RepoRow], raw: str, show_hidden: bool = False) -> FolderListing:
    root = _home()
    path = resolve_in_home(raw)
    _require_dir(path)
    by_path = _rows_by_path(rows)
    entries: list[FolderEntry] = []
    hidden = 0
    try:
        with os.scandir(path) as it:
            for seen, e in enumerate(it):
                if seen >= COMPLETE_SCAN_MAX:
                    break
                try:
                    if not e.is_dir():
                        continue
                except OSError:
                    continue
                if e.name.startswith(".") and not show_hidden:
                    hidden += 1
                    continue
                full = path / e.name
                if e.is_symlink():  # a link out of ~ is not listed; one inside is shown as its target
                    try:
                        full = full.resolve()
                    except (OSError, RuntimeError):
                        continue
                    if full != root and root not in full.parents:
                        continue
                is_git = (full / ".git").exists()
                row = by_path.get(full)
                entries.append(FolderEntry(
                    name=e.name, path=str(full), display=display(full), is_git=is_git,
                    github=_origin(full) if is_git else None, repo_id=row.id if row else None,
                ))
    except OSError:
        raise FsError(403, "unreadable", f"{display(path)} can't be read") from None
    entries.sort(key=lambda x: (not x.is_git, x.name.lower()))
    crumbs = [Crumb(name="~", path=str(root))]
    if path != root:
        cur = root
        for part in path.relative_to(root).parts:
            cur = cur / part
            crumbs.append(Crumb(name=part, path=str(cur)))
    parent = FolderRef(path=str(path.parent), display=display(path.parent)) if path != root else None
    return FolderListing(
        path=str(path), display=display(path), parent=parent, breadcrumbs=crumbs,
        shortcuts=_shortcuts(home, rows), entries=entries, hidden_count=hidden,
    )


def valid_name(name: str) -> bool:
    return (
        bool(name) and len(name) <= NAME_MAX and name not in {".", ".."} and name == name.strip()
        and not any(c in name for c in ("/", "\\", "\x00"))
    )


def mkdir(parent: str, name: str) -> MkdirResult:
    """Create `parent/name` (one level). Never overwrites: an existing name of any kind is a 409."""
    if not valid_name(name):
        raise FsError(422, "bad_name", "That name can't be used for a folder")
    base = resolve_in_home(parent)
    _require_dir(base)
    target = base / name
    try:
        os.mkdir(target)
    except FileExistsError:
        raise FsError(409, "exists", f"{name} already exists here") from None
    except PermissionError:
        raise FsError(403, "unreadable", f"{display(base)} can't be written to") from None
    except OSError as e:
        if e.errno in (errno.ENAMETOOLONG, errno.EINVAL):
            raise FsError(422, "bad_name", "That name can't be used for a folder") from None
        raise FsError(403, "write_failed", f"Can't create the folder in {display(base)}") from None
    return MkdirResult(path=str(target), display=display(target))


def verdict(rows: list[RepoRow], raw: str) -> FolderVerdict:
    path = resolve_in_home(raw)
    base = {"path": str(path), "display": display(path)}
    by_path = _rows_by_path(rows)
    if path in by_path:
        row = by_path[path]
        return FolderVerdict(**base, verdict="added", is_git=True, github=row.github, repo_id=row.id, repo_name=row.name)
    if not path.exists():
        _require_dir(path.parent)
        return FolderVerdict(**base, verdict="empty")
    _require_dir(path)
    top_raw = _git(path, "rev-parse", "--show-toplevel")
    top = Path(top_raw).resolve() if top_raw else None
    if top is not None and top != path and _home() not in top.parents:
        top = None  # ~ itself, or a repo above it, is not a project folder (and must not leak its path)
    if top is not None and top != path:
        return FolderVerdict(
            **base, verdict="inside_repo", is_git=True, top=FolderRef(path=str(top), display=display(top)),
            repo_id=by_path[top].id if top in by_path else None,
        )
    if top is not None:
        github = _origin(path)
        return FolderVerdict(**base, verdict="ready" if github else "git_no_remote", is_git=True, github=github)
    try:
        with os.scandir(path) as it:
            has_files = any(e.name not in IGNORED_FILES for e in it)
    except OSError:
        raise FsError(403, "unreadable", f"{display(path)} can't be read") from None
    return FolderVerdict(**base, verdict="files_no_git" if has_files else "empty")
