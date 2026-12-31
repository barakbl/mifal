"""Trying a part's usual test command once (#1488): `go test ./...`, `cargo test`, the `test` script of a package.json.

The command runs in a throwaway detached worktree of a commit, so that build output never lands in a run's worktree (and a
`target/` folder never gets committed). `classify` turns the exit code and the output into a `Trial`; nothing here writes the
profile (the callers do)."""

from __future__ import annotations

import logging
import re
import shutil
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from ..parts import Part
from .checks_runner import run_shell
from ..vcs import git_safe

log = logging.getLogger("mifal.part_trial")

#: the runner ran tests and some failed (not a build error, not a missing tool)
_TESTS_FAILED = re.compile(r"^--- FAIL:|test result: FAILED", re.MULTILINE)
_RAN_SOME = re.compile(r"^ok\s|running [1-9]\d* tests?\b|\b[1-9]\d* passed\b|Tests?\s+[1-9]\d* passed", re.MULTILINE)
_NO_TESTS = re.compile(r"\[no test files\]|running 0 tests|no tests found", re.IGNORECASE)
_LOCKS = (
    ("pnpm-lock.yaml", "pnpm install --frozen-lockfile"),
    ("yarn.lock", "yarn install --frozen-lockfile"),
    ("package-lock.json", "npm ci --no-audit --no-fund"),
)


@dataclass(frozen=True)
class Trial:
    ok: bool  # the command ran tests and exited 0
    tests_failed: bool = False  # the runner ran tests and some failed (`--- FAIL:`, `test result: FAILED`)
    reason: str = ""  # why not ok, one line
    output: str = ""


def _last_line(output: str) -> str:
    lines = [ln.strip() for ln in output.strip().splitlines() if ln.strip()]
    return lines[-1][:160] if lines else ""


def classify(command: str, code: int | None, output: str, *, timed_out: bool = False, timeout_s: int = 0) -> Trial:
    if timed_out:
        return Trial(False, False, f"timed out after {timeout_s} s", output)
    if code is None:
        return Trial(False, False, "could not be started", output)
    if code == 127 or "command not found" in output[-400:]:
        tool = (command.split() or ["the tool"])[0]
        return Trial(False, False, f"`{tool}` is not installed here", output)
    if code == 0:
        if _NO_TESTS.search(output) and not _RAN_SOME.search(output):
            return Trial(False, False, "it found no tests", output)
        return Trial(True, output=output)
    failed = bool(_TESTS_FAILED.search(output))
    last = _last_line(output)
    return Trial(False, failed, f"exits with {code}" + (f": {last}" if last else ""), output)


def note_of(command: str, trial: Trial) -> str:
    """The row note of a failed trial; it starts with `part_checks.TRIED`, so only a new explore tries it again."""
    return f"tried `{command}`: {trial.reason}"


def install_command(part: Part, tree: Path) -> str | None:
    """The frozen-lockfile install a JavaScript part needs before its tests run in a fresh worktree, else None."""
    if part.language not in ("JavaScript", "TypeScript"):
        return None
    d = tree / part.dir
    return next((cmd for lock, cmd in _LOCKS if (d / lock).is_file()), None)


def _git(repo: Path, *args: str) -> str:
    done = git_safe.run(["git", *args], cwd=repo, capture_output=True, text=True, timeout=300, check=False)
    if done.returncode != 0:
        raise OSError(f"git {' '.join(args)}: {done.stderr.strip()[:200]}")
    return done.stdout


def _forget(repo: Path, dest: Path) -> None:
    """Remove a worktree folder and git's record of it; a repo that is gone (a stopped runtime) leaves nothing to do."""
    shutil.rmtree(dest, ignore_errors=True)
    try:
        git_safe.run(["git", "worktree", "prune"], cwd=repo, capture_output=True, check=False)
    except OSError as exc:
        log.info("could not prune the worktrees of %s: %s", repo, exc)


@contextmanager
def throwaway_worktree(repo: Path, dest: Path, ref: str = "HEAD") -> Iterator[Path]:
    """A detached worktree of `ref` at `dest`, removed again when the body ends. The caller holds the git lock around
    this (it writes `.git`); the body does not need it."""
    if dest.exists():
        _forget(repo, dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    git_safe.add_worktree(_git, repo, dest, ref, ["--detach"])
    try:
        yield dest
    finally:
        try:
            _git(repo, "worktree", "remove", "--force", str(dest))
        except OSError as exc:
            log.warning("could not remove the trial worktree %s: %s", dest, exc)
            _forget(repo, dest)


async def try_command(
    tree: Path, part: Part, command: str, env: dict[str, str], timeout_s: int,
) -> Trial:
    """Run `command` once in the part's folder of `tree` (a throwaway worktree): the lockfile install first for JavaScript when
    `node_modules` is git-ignored. Never raises for a command that fails."""
    d = tree / part.dir
    install = install_command(part, tree)
    if install is not None:
        ignored = git_safe.run(["git", "check-ignore", "-q", "node_modules"], cwd=d, capture_output=True, check=False)
        if ignored.returncode == 0:
            res = await run_shell(install, cwd=d, env=env, timeout_s=timeout_s)
            if res.timed_out or res.exit_code != 0:
                return Trial(False, False, f"its dependencies could not be installed (`{install}`)", res.output)
    res = await run_shell(command, cwd=d, env=env, timeout_s=timeout_s)
    return classify(command, res.exit_code, res.output, timed_out=res.timed_out, timeout_s=timeout_s)
