"""Disk space: free space and the low-disk guard, the bounded pytest temp, the old-temp sweeper and ENOSPC detection (#359).

A full disk used to show up as a dozen unrelated errors. Everything about it lives here so the engine, the checks, the
merge stage and the board all read the same numbers."""
from __future__ import annotations

import errno
import getpass
import logging
import os
import shlex
import shutil
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

log = logging.getLogger("mifal.disk")

DEFAULT_MIN_GB = 10
HARD_MIN_GB = 3  # below this, syncs that write stop too
SWEEP_AGE_S = 2 * 3600
WAIT_POLL_S = 30  # how often a check or a merge stage looks again while it waits for space
TEMP_DIR_NAME = "pytest-tmp"
_GB = 1024 ** 3


def free_gb(path: str | os.PathLike[str]) -> float:
    """Free space on the volume of `path` in GB; 1e9 when it cannot be read (never blocks work on a bad probe)."""
    probe = Path(path)
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        return shutil.disk_usage(probe).free / _GB
    except OSError:
        return 1e9


def fmt_gb(value: float) -> str:
    return f"{value:.1f}"


def waiting_reason(free: float, need: float) -> str:
    return f"Waiting for disk space: {fmt_gb(free)} GB free, needs {need:g} GB"


def low(path: str | os.PathLike[str], min_gb: float) -> str | None:
    """The waiting reason when the volume of `path` has less than `min_gb` free, else None. Looks up `free_gb` at call time."""
    free = free_gb(path)
    return waiting_reason(free, min_gb) if free < min_gb else None


def is_enospc(value: object) -> bool:
    """True for an `OSError` with errno 28 or any text naming it (`Errno 28`, `No space left on device`)."""
    if isinstance(value, OSError):
        if value.errno == errno.ENOSPC:
            return True
    text = str(value)
    return "Errno 28" in text or "No space left on device" in text


@contextmanager
def bounded_pytest_temp(parent: Path, base_env: dict[str, str] | None = None) -> Iterator[dict[str, str]]:
    """A temp folder inside `parent` for one test step, removed when the step ends (pass or fail). Yields the env that
    points pytest's `--basetemp` and `TMPDIR` at it; `PYTEST_ADDOPTS` keeps what the caller already had.

    `parent` is under `.mifal/runtime/`, inside the repository's checkout, so `GIT_CEILING_DIRECTORIES` stops git at the
    folder: a test's temp project is outside any repository, as in `/tmp` (a git lookup there would find the checkout)."""
    folder = Path(parent) / TEMP_DIR_NAME
    folder.mkdir(parents=True, exist_ok=True)
    env = base_env or {}
    existing = env.get("PYTEST_ADDOPTS", os.environ.get("PYTEST_ADDOPTS", ""))
    addopts = f"{existing} --basetemp={shlex.quote(str(folder / 'base'))}".strip()
    ceilings = env.get("GIT_CEILING_DIRECTORIES", os.environ.get("GIT_CEILING_DIRECTORIES", ""))
    ceiling = os.pathsep.join(p for p in (ceilings, str(folder.resolve())) if p)
    try:
        yield {"PYTEST_ADDOPTS": addopts, "TMPDIR": str(folder), "GIT_CEILING_DIRECTORIES": ceiling}
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def sweep_pytest_temp(
    root: str | os.PathLike[str] | None = None, older_than_s: float = SWEEP_AGE_S, now: float | None = None,
) -> list[Path]:
    """Delete `pytest-NNN` and `garbage-*` folders older than `older_than_s` in `<root>/pytest-of-<user>/`.
    `pytest-current` and recent folders stay. Never raises. Returns what was deleted."""
    deleted: list[Path] = []
    try:
        base = Path(root if root is not None else tempfile.gettempdir()) / f"pytest-of-{getpass.getuser()}"
        if not base.is_dir():
            return deleted
        cutoff = (now if now is not None else time.time()) - older_than_s
        for entry in base.iterdir():
            name = entry.name
            if name == "pytest-current" or entry.is_symlink():
                continue
            if not (name.startswith("pytest-") or name.startswith("garbage-")) or not entry.is_dir():
                continue
            try:
                if entry.stat().st_mtime >= cutoff:
                    continue
                shutil.rmtree(entry, ignore_errors=True)
                if not entry.exists():
                    deleted.append(entry)
            except OSError as exc:
                log.warning("temp sweep: could not remove %s: %s", entry, exc)
    except Exception as exc:  # noqa: BLE001 - housekeeping never breaks the engine
        log.warning("temp sweep failed: %s", exc)
    return deleted
