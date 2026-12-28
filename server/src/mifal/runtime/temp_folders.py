"""The `mifal-*` folders in the temp folder (#1482): scratch homes of a phone audit, a design check or its walk, port blocks.

Over 5,000 of them were found on one machine. `sweep` removes a folder when its marked work has ended (the mark file
holds the owner process: gone) or when it is older than 3 days, and only when no program uses it. `remove_named` does
the same for the folders named in the command lines of programs that were just stopped.

Removed files do not come back, so any doubt leaves the folder: if the open files and working folders of the machine
cannot be read, nothing is removed; a link is never followed or removed; the folder of a Lab copy (it has its own sweep),
a folder that holds the mifal home or a registered repo, and a folder of another user stay."""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path

from .. import lab_copy
from . import leftovers

log = logging.getLogger("mifal.temp_folders")

PREFIX = "mifal-"
MARK_FILE = ".mifal-mark.json"
OLD_AFTER_S = 3 * 86400.0
_lock = threading.Lock()  # one sweep at a time in this process: runtimes of several repos share one temp folder


def temp_dir() -> Path:
    return Path(tempfile.gettempdir())


def mark(folder: Path) -> None:
    """Say who owns this folder: the process that made it (and, with the pid, its start time)."""
    me = os.getpid()
    owner = {"owner_pid": me, "owner_start": leftovers.read_starts([me]).get(me, 0)}
    try:
        (folder / MARK_FILE).write_text(json.dumps(owner), encoding="utf-8")
    except OSError as exc:  # a folder without a mark is only swept by age
        log.warning("could not mark %s: %s", folder, exc)


def _owner_gone(folder: Path) -> bool:
    """True when the folder's mark names a process that is no longer there (a pid with another start time is gone too)."""
    try:
        data = json.loads((folder / MARK_FILE).read_text(encoding="utf-8"))
        pid, started = int(data["owner_pid"]), int(data.get("owner_start") or 0)
    except (OSError, ValueError, KeyError, TypeError):
        return False
    now = leftovers.starts_known([pid])
    if now is None:
        return False  # cannot tell
    return pid not in now or bool(started and not leftovers.same_start(now[pid], started))


def _newest(folder: Path) -> float:
    """The newest change of the folder and of its direct children (links are looked at, not followed)."""
    newest = folder.lstat().st_mtime
    with os.scandir(folder) as it:
        for entry in it:
            try:
                newest = max(newest, entry.stat(follow_symlinks=False).st_mtime)
            except OSError:
                continue
    return newest


# ---- what is in use -----------------------------------------------------------------------------------------


def _open_paths() -> list[str] | None:
    """The working folders and open files of every process of this user, and their command lines. None when they cannot be read."""
    uid = os.getuid()
    out: list[str] = []
    proc = Path("/proc")
    if (proc / "self" / "fd").exists():
        for entry in proc.iterdir():
            if not entry.name.isdigit():
                continue
            try:
                if entry.stat().st_uid != uid:
                    continue
            except OSError:
                continue
            for link in [entry / "cwd", *_fds(entry / "fd")]:
                try:
                    out.append(os.readlink(link))
                except OSError:
                    continue
        return out
    try:
        res = subprocess.run(["lsof", "-nP", "-u", str(uid), "-Fn"], capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    lines = [ln[1:] for ln in res.stdout.splitlines() if ln.startswith("n")]
    return lines or None  # no output at all: lsof did not work, it never has nothing open


def _fds(directory: Path) -> list[Path]:
    try:
        return list(directory.iterdir())
    except OSError:
        return []


def _commands() -> list[str] | None:
    try:
        table = leftovers.read_table()
    except Exception:  # noqa: BLE001
        return None
    return [row.command for row in table.values()]


#: reads the open files; tests replace it (the suite's conftest stubs it so no test reads the real machine)
read_open: Callable[[], list[str] | None] = _open_paths
read_commands: Callable[[], list[str] | None] = _commands


def _users() -> tuple[list[str], list[str]] | None:
    paths, commands = read_open(), read_commands()
    if paths is None or commands is None:
        return None
    return paths, commands


def _in_use(folder: Path, users: tuple[list[str], list[str]]) -> bool:
    paths, commands = users
    names = {str(folder), str(folder.resolve())}
    prefixes = tuple(n.rstrip("/") + "/" for n in names)
    if any(p.rstrip("/") in names or p.startswith(prefixes) for p in paths):
        return True
    # by its unique name: `/var` and `/private/var` read the same
    own = re.compile(rf"(?<![\w-]){re.escape(folder.name)}(?![\w-])")
    return any(own.search(cmd) for cmd in commands)


# ---- the sweep ------------------------------------------------------------------------------------------------


def _holds(folder: Path, keep: Iterable[Path | str | None]) -> bool:
    """The folder is, holds or lies in something that must stay (the mifal home, a registered repo)."""
    try:
        here = folder.resolve()
    except OSError:
        return True
    for k in keep:
        if k is None:
            continue
        try:
            other = Path(k).resolve()
        except OSError:
            return True
        if other == here or other.is_relative_to(here) or here.is_relative_to(other):
            return True
    return False


def _candidate(entry: os.DirEntry[str], now: float, older_than_s: float, keep: Iterable[Path | str | None]) -> bool:
    if not entry.name.startswith(PREFIX) or entry.is_symlink():
        return False
    try:
        if not entry.is_dir(follow_symlinks=False) or entry.stat(follow_symlinks=False).st_uid != os.getuid():
            return False
        folder = Path(entry.path)
        if (folder / lab_copy.MARK).exists() or _holds(folder, keep):
            return False
        return _owner_gone(folder) or now - _newest(folder) > older_than_s
    except OSError:
        return False


def _remove(folder: Path) -> bool:
    shutil.rmtree(folder, ignore_errors=True)  # `rmtree` removes a link inside, it never follows it
    return not folder.exists()


def sweep(
    *, now: float | None = None, older_than_s: float = OLD_AFTER_S, temp: Path | None = None,
    keep: Iterable[Path | str | None] = (),
) -> list[Path]:
    """Remove the `mifal-*` folders of the temp folder whose marked owner is gone, or that are older than `older_than_s`,
    when no program uses them. Never raises. Returns what was removed."""
    if not _lock.acquire(blocking=False):
        return []
    try:
        base = temp or temp_dir()
        at = time.time() if now is None else now
        keep = list(keep)
        with os.scandir(base) as it:
            found = [Path(e.path) for e in it if _candidate(e, at, older_than_s, keep)]
        if not found:
            return []
        users = _users()
        if users is None:  # cannot tell what is in use: remove nothing
            log.warning("temp sweep: could not read the open files; %d folders stay", len(found))
            return []
        return [f for f in found if not _in_use(f, users) and _remove(f)]
    except Exception as exc:  # noqa: BLE001 - housekeeping never breaks the engine
        log.warning("temp sweep failed: %s", exc)
        return []
    finally:
        _lock.release()


_PATH = re.compile(r"(/[^\s\"']+)")


def named_in(commands: Iterable[str], temp: Path | None = None) -> list[Path]:
    """The `mifal-*` folders (directly in the temp folder) that these command lines name."""
    bases = {temp or temp_dir()}
    bases |= {b.resolve() for b in bases}
    found: dict[Path, None] = {}
    for cmd in commands:
        for text in _PATH.findall(cmd):
            path = Path(text)
            for base in bases:
                try:
                    rel = path.relative_to(base)
                except ValueError:
                    continue
                if rel.parts and rel.parts[0].startswith(PREFIX):
                    found[base / rel.parts[0]] = None
    return list(found)


def keep_list(root: Path | str | None, home: Path | str | None) -> list[Path] | None:
    """The folders a clean-up must never remove: this repo, this mifal home and every checkout in the registry of the home.
    None when the registry cannot be read (or is empty): with any doubt about what is a repo, nothing is removed."""
    from .. import doctor

    home_path = Path(home) if home else leftovers.home_path()
    roots = doctor.registered_roots(home_path)
    if not roots:
        return None
    return [*([Path(root)] if root else []), home_path, *roots]


def remove_named(
    commands: Iterable[str], *, temp: Path | None = None, keep: Iterable[Path | str | None] = (),
) -> list[Path]:
    """After programs were stopped: remove the `mifal-*` temp folders their command lines named, with the same guards as
    `sweep` (a link, a Lab copy, another user's folder, the home or a repo stay; nothing when the open files cannot be read)."""
    if not _lock.acquire(blocking=False):
        return []
    try:
        keep = list(keep)
        cands = []
        for folder in named_in(commands, temp):
            try:
                if (folder.is_symlink() or not folder.is_dir() or folder.stat().st_uid != os.getuid()
                        or (folder / lab_copy.MARK).exists() or _holds(folder, keep)):
                    continue
            except OSError:
                continue
            cands.append(folder)
        users = _users() if cands else None
        if users is None:
            return []
        return [f for f in cands if not _in_use(f, users) and _remove(f)]
    except Exception as exc:  # noqa: BLE001
        log.warning("temp folders of stopped programs: %s", exc)
        return []
    finally:
        _lock.release()
