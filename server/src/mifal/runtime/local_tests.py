"""The tests a local test check runs: the ones near the change, or everything (docs/repo-knowledge.md, "Local tests").

With the repo setting `local_tests: near_change` the executor narrows the repo's test command to the files that differ
from the run's base (`select_near_change`) and hands it to the check through `MIFAL_TEST_CMD`. GitHub CI runs the full
suite before a merge, so the local step only has to catch what the change touches. A change that can affect any test,
a command that cannot be narrowed, or a repo without CI on pull requests runs everything. No I/O besides reading the
worktree for the import graph."""

from __future__ import annotations

import fnmatch
import shlex
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Literal

from . import targeted_tests as tt

Mode = Literal["narrowed", "everything", "none"]

#: file names that configure or feed every test
_GLOBAL_NAMES = frozenset({
    "conftest.py", "pyproject.toml", "package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "uv.lock",
    "poetry.lock", "setup.cfg", "pytest.ini", "tox.ini",
})
_GLOBAL_PATTERNS = ("vitest.config.*", "vite.config.*", "jest.config.*", "tsconfig*.json")
_TEST_DIRS = frozenset({"tests", "test", "__tests__"})
_DOC_SUFFIXES = (".md", ".mdx", ".rst", ".txt")


@dataclass(frozen=True)
class LocalPlan:
    mode: Mode
    #: the `MIFAL_TEST_CMD` to set (narrowed only)
    env_cmd: str | None = None
    tests: list[str] = field(default_factory=list)
    #: why everything runs (everything only)
    reason: str = ""
    #: what the step summary and the PR text say
    note: str = ""


def is_doc(path: str) -> bool:
    return path.endswith(_DOC_SUFFIXES) or path.startswith("docs/")


def _is_e2e(path: str) -> bool:
    return path.startswith("web/") and "e2e" in path.split("/")[:-1]


def affects_every_test(path: str) -> bool:
    """A changed file that can change what any test does: configuration, lockfiles, CI, helpers and fixtures."""
    if is_doc(path):
        return False
    p = PurePosixPath(path)
    if p.name in _GLOBAL_NAMES or any(fnmatch.fnmatch(p.name, pat) for pat in _GLOBAL_PATTERNS):
        return True
    if p.parts and p.parts[0] == ".github":
        return True
    return bool(set(p.parts[:-1]) & _TEST_DIRS) and not tt.is_test_file(path)


def _everything(reason: str) -> LocalPlan:
    return LocalPlan("everything", reason=reason, note=f"Ran everything: {reason}")


def plan_local_tests(
    root: Path, changed: list[str] | None, previous_failed: list[str], base_command: str | None,
    quarantined: list[str], ci_ok: bool, ci_reason: str = "",
) -> LocalPlan:
    if changed is None:
        return _everything("the changed files are unknown")
    changed = sorted(set(changed))
    if not changed:
        return _everything("no changed files were found")
    for f in changed:
        if affects_every_test(f):
            return _everything(f"`{f}` changed")
    if not ci_ok:
        return _everything(ci_reason or "CI does not cover the full suite before a merge")
    if all(is_doc(f) or _is_e2e(f) for f in changed):
        kind = "docs" if all(is_doc(f) for f in changed) else "docs and e2e specs"
        return LocalPlan("none", note=f"Only {kind} changed: no tests run; CI runs the full suite")
    if not base_command or not base_command.strip():
        return _everything("this repo has no test command")
    segments = tt._segments(base_command)
    if not segments or any(tt._runner(cmd) is None for _, cmd in segments):
        return _everything("the test command cannot be narrowed")
    sel = tt.select_near_change(root, changed, previous_failed)
    sources = [f for f in changed if not tt.is_test_file(f) and not is_doc(f) and not _is_e2e(f)]
    if not sel.tests:
        if sources:
            return _everything("no tests were found for the changed files")
        return LocalPlan("none", note="No test files changed or mapped: no tests run; CI runs the full suite")
    cmds = tt.build_commands(base_command, sel.tests, quarantined)
    if not cmds:
        return _everything("the test command cannot be narrowed")
    env_cmd = " && ".join(f"(cd {shlex.quote(c.cwd)} && {c.command})" if c.cwd else c.command for c in cmds)
    n = len(sel.tests)
    limit = f" ({n} of {sel.total_mapped} mapped)" if sel.limited else ""
    return LocalPlan(
        "narrowed", env_cmd=env_cmd, tests=sel.tests,
        note=f"Ran {n} test file{'s' if n != 1 else ''} near the change{limit}; CI runs the full suite",
    )
