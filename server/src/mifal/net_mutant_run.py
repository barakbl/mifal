"""Judge mutants against the harness: each in a throwaway copy of the repo, so the working tree is never written."""

from __future__ import annotations

import logging
import os
import shlex
import shutil
import signal
import subprocess
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from . import net_mutate
from .runtime import wall  # #1472: the Coder's tests run in the step's wall
from .schemas import Mutant

log = logging.getLogger("mifal.net")

MUTANT_TIMEOUT = 600  # seconds per mutant; the baseline gets twice that
MAX_TOTAL_S = 1800.0  # all the mutants of one call: the rest stay unjudged (`killed=None`) and a later round takes them
#: left out of the copy at any depth
_SKIP = (".git", ".mifal", "node_modules", "__pycache__")
#: left out of the copy at the top of the repo only: a source folder `src/dist` or `app/coverage` is code
_SKIP_TOP = (".venv", "dist", "coverage")

# (argv, cwd, timeout) -> exit code; raises subprocess.TimeoutExpired or OSError
Runner = Callable[[list[str], Path, float], int]


def subprocess_runner(argv: list[str], cwd: Path, timeout: float) -> int:
    """Run in its own session so a timeout kills the whole process group (node, browsers, servers), not only the child."""
    proc = subprocess.Popen(wall.wrapped(argv), cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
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
    anywhere = shutil.ignore_patterns(*_SKIP)

    def ignore(here: str, names: list[str]) -> set[str]:
        skipped = set(anywhere(here, names))
        if Path(here) == root:
            skipped |= {n for n in names if n in _SKIP_TOP}
        return skipped

    shutil.copytree(root, dest, ignore=ignore, symlinks=True, dirs_exist_ok=True)
    modules = root / "node_modules"
    if modules.is_dir():
        os.symlink(modules, dest / "node_modules")


def judge(root: Path, command: str, mutants: list[Mutant], *, run: Runner = subprocess_runner,
          timeout: float = MUTANT_TIMEOUT, budget_s: float = MAX_TOTAL_S, reasons: list[str] | None = None) -> list[Mutant]:
    """Run `command` on the unmutated copy (it must pass), then on each mutant: a failing run (or a hang) kills it.
    A mutant that cannot be launched, or that is left when `budget_s` runs out, stays unjudged (`killed=None`). A failing
    baseline judges nothing; the reason goes to `reasons`. One copy of the repo serves every mutant: each is written into it and put back after."""
    if not mutants:
        return []
    try:
        argv = shlex.split(command)
    except ValueError as exc:
        log.warning("harness command %r cannot be parsed: %s", command, exc)
        _why(reasons, f"the test command cannot be read: {exc}")
        return []
    if not argv:
        _why(reasons, "the test command is empty")
        return []
    with tempfile.TemporaryDirectory(prefix="mifal-mutants-") as tmp:
        base = Path(tmp) / "base"
        try:
            prepare_copy(root, base)
            code = run(argv, base, timeout * 2)
        except subprocess.TimeoutExpired:
            log.warning("the harness timed out on the unmutated tree; no mutant judged")
            _why(reasons, "the test command timed out on the untouched code")
            return []
        except OSError as exc:
            log.warning("the harness could not run on the unmutated tree: %s", exc)
            _why(reasons, f"the test command could not start: {exc}")
            return []
        if code != 0:
            log.warning("the harness fails on the unmutated tree (exit %s); no mutant judged", code)
            _why(reasons, f"the test command failed on the untouched code (exit {code})")
            return []
        out: list[Mutant] = []
        deadline = time.monotonic() + budget_s
        for m in mutants:
            if time.monotonic() >= deadline:
                log.warning("the mutant budget (%ss) ran out: the rest stay unjudged", int(budget_s))
                out.append(m.model_copy(update={"killed": None}))
                continue
            out.append(m.model_copy(update={"killed": _judge_one(argv, m, base, run, timeout)}))
        return out


def _why(reasons: list[str] | None, text: str) -> None:
    if reasons is not None:
        reasons.append(text)


def _judge_one(argv: list[str], m: Mutant, copy: Path, run: Runner, timeout: float) -> bool | None:
    """Write the mutant into `copy`, run the harness, put the file back."""
    if Path(m.file).is_absolute() or ".." in Path(m.file).parts:  # never write outside the copy
        log.warning("mutant file %s is outside the copy: not judged", m.file)
        return None
    target = copy / m.file
    try:
        original = target.read_text(encoding="utf-8")
        target.write_text(net_mutate.apply(original, m), encoding="utf-8")
    except (OSError, ValueError, IndexError) as exc:
        log.warning("mutant %s:%s could not be judged: %s", m.file, m.line, exc)
        return None
    try:
        return run(argv, copy, timeout) != 0
    except subprocess.TimeoutExpired:
        return True
    except OSError as exc:
        log.warning("mutant %s:%s could not be judged: %s", m.file, m.line, exc)
        return None
    finally:
        target.write_text(original, encoding="utf-8")
