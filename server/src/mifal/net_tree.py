"""The tree the net measures: a detached checkout of `origin/<base>` under `.mifal/runtime/net/<issue>/tree`.

The owner's checkout can lack the tickets the net merged and is never written to. The tree is removed after the step; every
`node_modules` of the checkout is linked into it, so nothing is installed again."""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

from .config import Project
from .vcs import git_safe

log = logging.getLogger("mifal.net")

GIT_TIMEOUT = 180
MAX_LINKS = 20


class TreeError(Exception):
    """The tree could not be made; the message says why, in plain words."""


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return git_safe.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=GIT_TIMEOUT, check=False)  # noqa: S603, S607


def _ref(root: Path, base: str) -> str | None:
    """`origin/<base>` after a fetch; the local `<base>` when the repo has no origin (or it cannot be reached)."""
    _git(root, "fetch", "--quiet", "origin", base)  # a failure is fine: the ref we have is the best we know
    for ref in (f"origin/{base}", base):
        if _git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").returncode == 0:
            return ref
    return None


def link_node_modules(src: Path, dest: Path) -> None:
    """Link every `node_modules` of `src` (not inside another one) to the same place in `dest`."""
    n = 0
    for here, dirs, _files in os.walk(src):
        dirs[:] = [d for d in dirs if d not in (".git", ".mifal")]
        if "node_modules" in dirs:
            dirs.remove("node_modules")
            rel = Path(here).relative_to(src) / "node_modules"
            target = dest / rel
            if target.parent.is_dir() and not target.exists() and n < MAX_LINKS:
                os.symlink(src / rel, target)
                n += 1


@contextlib.contextmanager
def measure_tree(project: Project, base: str, issue: int) -> Iterator[Path]:
    """The checkout of the base branch to measure in; it is removed on the way out."""
    try:
        ref = _ref(project.root, base)
    except (OSError, subprocess.SubprocessError) as exc:
        raise TreeError(f"git could not be run: {exc}") from exc
    if ref is None:
        raise TreeError(f"the base branch {base} was not found in the repo")
    with checkout(project, ref, issue, "tree") as tree:
        yield tree


@contextlib.contextmanager
def pr_tree(project: Project, pr: int, sha: str, issue: int) -> Iterator[Path]:
    """The checkout of a pull request's head commit (a net ticket changes only the net folder, so it is the base plus
    its scenarios)."""
    root = project.root
    try:
        if _git(root, "cat-file", "-e", f"{sha}^{{commit}}").returncode != 0:
            fetched = _git(root, "fetch", "--quiet", "origin", f"pull/{pr}/head")
            if fetched.returncode != 0:
                raise TreeError(f"the head of PR #{pr} could not be fetched: {fetched.stderr.strip()[:200]}")
    except (OSError, subprocess.SubprocessError) as exc:
        raise TreeError(f"git could not be run: {exc}") from exc
    with checkout(project, sha, issue, f"pr-{pr}") as tree:
        yield tree


@contextlib.contextmanager
def checkout(project: Project, ref: str, issue: int, name: str) -> Iterator[Path]:
    root = project.root
    tree = project.mifal_dir / "runtime" / "net" / str(issue) / name
    if tree.exists():  # left by a step that died
        _remove(root, tree)
    tree.parent.mkdir(parents=True, exist_ok=True)
    try:
        done = git_safe.add_worktree(lambda cwd, *a: _git(cwd, *a), root, tree, ref, ["--detach", "--force"])
    except (OSError, subprocess.SubprocessError) as exc:
        raise TreeError(f"git could not make the checkout: {exc}") from exc
    if done.returncode != 0:
        raise TreeError(f"git could not make the checkout of {ref}: {done.stderr.strip()[:200]}")
    try:
        link_node_modules(root, tree)
        yield tree
    finally:
        _remove(root, tree)


def _remove(root: Path, tree: Path) -> None:
    try:
        _git(root, "worktree", "remove", "--force", str(tree))
    except (OSError, subprocess.SubprocessError):
        log.warning("could not remove the net checkout %s with git", tree, exc_info=True)
    shutil.rmtree(tree, ignore_errors=True)
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        _git(root, "worktree", "prune")
