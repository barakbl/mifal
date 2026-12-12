"""Judge mutants against the harness: each in a throwaway copy of the repo, so the working tree is never written."""

from __future__ import annotations

import logging
import os
import shlex
import shutil
import signal
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

from . import net_mutate
from .schemas import Mutant

log = logging.getLogger("mifal.net")

MUTANT_TIMEOUT = 600  # seconds per mutant; the baseline gets twice that
_SKIP = (".git", ".mifal", "node_modules", "__pycache__", ".venv", "dist", "coverage")

# (argv, cwd, timeout) -> exit code; raises subprocess.TimeoutExpired or OSError
Runner = Callable[[list[str], Path, float], int]


def subprocess_runner(argv: list[str], cwd: Path, timeout: float) -> int:
    """Run in its own session so a timeout kills the whole process group (node, browsers, servers), not only the child."""
    proc = subprocess.Popen(argv, cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True)
    try:
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        raise
    except BaseException:
        _kill_group(proc)
        raise


def _kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        proc.kill()
    proc.wait()


def prepare_copy(root: Path, dest: Path) -> None:
    """Copy the repo to `dest` without VCS, state and build dirs; `node_modules` is linked, not copied."""
    shutil.copytree(root, dest, ignore=shutil.ignore_patterns(*_SKIP), symlinks=True, dirs_exist_ok=True)
    modules = root / "node_modules"
    if modules.is_dir():
        os.symlink(modules, dest / "node_modules")


def judge(root: Path, command: str, mutants: list[Mutant], *, run: Runner = subprocess_runner,
          timeout: float = MUTANT_TIMEOUT) -> list[Mutant]:
    """Run `command` on the unmutated copy (it must pass), then on each mutant: a failing run (or a hang) kills it.
    A mutant that cannot be launched stays unjudged (`killed=None`). A failing baseline judges nothing."""
    if not mutants:
        return []
    try:
        argv = shlex.split(command)
    except ValueError as exc:
        log.warning("harness command %r cannot be parsed: %s", command, exc)
        return []
    if not argv:
        return []
    with tempfile.TemporaryDirectory(prefix="mifal-mutants-") as tmp:
        base = Path(tmp) / "base"
        try:
            prepare_copy(root, base)
            code = run(argv, base, timeout * 2)
        except subprocess.TimeoutExpired:
            log.warning("the harness timed out on the unmutated tree; no mutant judged")
            return []
        except OSError as exc:
            log.warning("the harness could not run on the unmutated tree: %s", exc)
            return []
        if code != 0:
            log.warning("the harness fails on the unmutated tree (exit %s); no mutant judged", code)
            return []
        out: list[Mutant] = []
        for i, m in enumerate(mutants):
            out.append(m.model_copy(update={"killed": _judge_one(root, argv, m, Path(tmp) / f"m{i}", run, timeout)}))
        return out


def _judge_one(root: Path, argv: list[str], m: Mutant, dest: Path, run: Runner, timeout: float) -> bool | None:
    try:
        prepare_copy(root, dest)
        target = dest / m.file
        target.write_text(net_mutate.apply(target.read_text(encoding="utf-8"), m), encoding="utf-8")
        return run(argv, dest, timeout) != 0
    except subprocess.TimeoutExpired:
        return True
    except (OSError, ValueError, IndexError) as exc:
        log.warning("mutant %s:%s could not be judged: %s", m.file, m.line, exc)
        return None
    finally:
        shutil.rmtree(dest, ignore_errors=True)
