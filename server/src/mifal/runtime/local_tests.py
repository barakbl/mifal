"""The tests a local test check runs: the ones near the change, or everything (docs/repo-knowledge.md, "Local tests").

With the repo setting `local_tests: near_change` the executor narrows the repo's test command to the files that differ
from the run's base (`select_near_change`) and hands it to the check through `MIFAL_TEST_CMD`. GitHub CI runs the full
suite before a merge, so the local step only has to catch what the change touches. With that CI, nothing runs everything
locally (#386): a changed test helper runs the tests that import it (capped like any selection), and a changed config,
lockfile or CI file runs nothing extra, because CI runs the full suite on it. A command that cannot be narrowed, or a
repo without CI on pull requests, runs everything. No I/O besides reading the
worktree for the import graph."""

from __future__ import annotations

import fnmatch
import shlex
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Literal

from . import targeted_tests as tt
from . import testmap
from .depth import matches_paths

Mode = Literal["narrowed", "everything", "none", "mapped"]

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
    #: the `MIFAL_TEST_CMD` to set (narrowed; a mapped plan gets it from the executor, next to `MIFAL_SELECTED_TESTS`)
    env_cmd: str | None = None
    tests: list[str] = field(default_factory=list)
    #: why everything runs (everything only)
    reason: str = ""
    #: what the step summary and the PR text say
    note: str = ""
    #: #1526: the commands of the umbrella's test list that run first (each in its own subshell, already in `env_cmd`)
    listed: tuple[str, ...] = ()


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


def _importable(path: str) -> bool:
    """A shared file that tests import (a test helper module): the tests that import it are its tests. `conftest.py` is
    never imported, so it is not one."""
    return path.endswith(".py") and PurePosixPath(path).name != "conftest.py"


def _opt_in_note(files: list[str]) -> str:
    """#1498: pytest runs none of them (an `e2e` folder, or the repo's marker filter leaves them out)."""
    from . import test_outcome

    return (f"No test ran: {test_outcome.names_of(files)} is an opt-in test that a normal run leaves out; "
            "CI runs the full suite")


def _ci_decides_note(files: list[str]) -> str:
    shown = ", ".join(f"`{f}`" for f in files[:3]) + (f" and {len(files) - 3} more" if len(files) > 3 else "")
    return f"{shown} changed: not run here; CI runs the full suite"


def plan_local_tests(
    root: Path, changed: list[str] | None, previous_failed: list[str], base_command: str | None,
    quarantined: list[str], ci_ok: bool, ci_reason: str = "",
) -> LocalPlan:
    if changed is None:
        return _everything("the changed files are unknown")
    changed = sorted(set(changed))
    if not changed:
        return _everything("no changed files were found")
    shared = [f for f in changed if affects_every_test(f)]
    if not ci_ok:
        if shared:
            return _everything(f"`{shared[0]}` changed")
        return _everything(ci_reason or "CI does not cover the full suite before a merge")
    # CI runs the full suite: a shared file is no reason to run everything here. A helper module counts as a source
    # (the tests that import it run); a config, lockfile or CI file is left to CI.
    left_to_ci = [f for f in shared if not _importable(f)]
    changed = [f for f in changed if f not in left_to_ci]
    if not changed:
        return LocalPlan("none", note=_ci_decides_note(left_to_ci))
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
        if sel.opt_in and not sources:
            return LocalPlan("none", note=_opt_in_note(sel.opt_in))
        if sources:
            return LocalPlan("none", note="No tests were found for the changed files: none run here; CI runs the full suite")
        return LocalPlan("none", note="No test files changed or mapped: no tests run; CI runs the full suite")
    cmds = tt.build_commands(base_command, sel.tests, quarantined, progress=True, root=root)
    if not cmds:
        return _everything("the test command cannot be narrowed")
    env_cmd = " && ".join(f"(cd {shlex.quote(c.cwd)} && {c.command})" if c.cwd else c.command for c in cmds)
    n = len(sel.tests)
    limit = f" ({n - len(sel.scan)} of {sel.total_mapped} mapped)" if sel.limited else ""
    if sel.scan:
        limit += f", incl. {len(sel.scan)} repo-wide scan test{'s' if len(sel.scan) != 1 else ''}"
    return LocalPlan(
        "narrowed", env_cmd=env_cmd, tests=sel.tests,
        note=f"Ran {n} test file{'s' if n != 1 else ''} near the change{limit}; CI runs the full suite",
    )


def plan_mapped_tests(
    root: Path, changed: list[str] | None, previous_failed: list[str], tm: testmap.CoverageMap | None,
    unusable: str, ci_ok: bool, every_globs: list[str],
) -> LocalPlan | None:
    """The server test files the test map selects for `changed` (#255). None means "the map has no say": the caller
    keeps today's logic. That is the case when CI does not cover the full suite (the board never gets a selection), when
    there is no map, and when the map selects no Python test while other files changed (the web tests still run)."""
    if not ci_ok or (tm is None and not unusable):
        return None
    if tm is None:
        return None  # an unusable map (not an ancestor of the base, ...): the import rule of `plan_local_tests` decides
    if changed is None:
        return _everything("the changed files are unknown")
    changed = sorted(set(changed))
    if not changed:
        return _everything("no changed files were found")
    if all(is_doc(f) or _is_e2e(f) for f in changed):
        kind = "docs" if all(is_doc(f) for f in changed) else "docs and e2e specs"
        return LocalPlan("none", note=f"Only {kind} changed: no tests run; CI runs the full suite")
    files: list[str] | None = None

    def import_fallback(path: str) -> set[str]:
        nonlocal files
        if files is None:
            files = tt._walk(root)
        return tt._map_sources(root, files, {path})

    existing = {f for f in tt._walk(root) if f.endswith(".py") and tt.is_test_file(f)}
    # CI runs the full suite (`ci_ok`): a shared file selects the tests that import it (a helper module) or nothing (a
    # config, lockfile or CI file), never everything (#386)
    shared = [f for f in changed if affects_every_test(f) or testmap.matches_any(f, every_globs)]
    helper_tests: set[str] = set()
    for f in shared:
        if _importable(f):
            helper_tests |= {t for t in import_fallback(f) if t in existing}
    rest = [f for f in changed if f not in shared]
    sel = testmap.select(tm, rest, previous_failed, existing, lambda f: False, import_fallback)
    if sel.everything:
        # an unmapped source, or a selection above `testmap.MAX_SHARE` (a change to core code that nearly every test
        # runs through): the map has no useful say. The import rule of `plan_local_tests` decides, capped like any
        # selection; never everything, CI runs the full suite (#386)
        return None
    opt_in: list[str] = []
    if sel.tests:  # #1498: an opt-in file would run no test
        kept, opt_in = tt.split_opt_in(root, sel.tests)
        if opt_in:
            sel = testmap.MapSelection(tests=kept, share=len(kept) / sel.total if sel.total else 1.0, total=sel.total)
    if helper_tests:
        picked = sorted(set(sel.tests) | helper_tests)
        if len(picked) > tt.MAX_AFTER_REBASE:
            return None  # a widely used helper: `plan_local_tests` caps the selection like any other
        sel = testmap.MapSelection(tests=picked, share=len(picked) / sel.total if sel.total else 1.0, total=sel.total)
    if not sel.tests:
        if opt_in:
            return LocalPlan("none", note=_opt_in_note(opt_in))
        if shared and not rest:
            return LocalPlan("none", note=_ci_decides_note(shared))
        return None
    n = len(sel.tests)
    return LocalPlan(
        "mapped", tests=sel.tests,
        note=f"Ran {n} of {sel.total:,} test file{'s' if sel.total != 1 else ''}, selected by the map of {tm.short}; "
             "CI runs the full suite",
    )


#: the end of the plan notes above; a work ticket of an autonomous umbrella says where the rest runs instead (#1526)
FULL_SUITE_NOTE = "CI runs the full suite"
AT_THE_GATE_NOTE = "all tests run at the gate"


def at_the_gate(plan: LocalPlan) -> LocalPlan:
    """The plan of a work ticket: the same tests, and a note that says the full suite runs at the umbrella's gate."""
    if FULL_SUITE_NOTE not in plan.note:
        return plan
    return replace(plan, note=plan.note.replace(FULL_SUITE_NOTE, AT_THE_GATE_NOTE))


@dataclass(frozen=True)
class ListMatch:
    #: the `run` of each entry of the list that a changed file matches, once each, in list order
    runs: list[str]
    #: the changed files some entry matched, and those none did
    matched: list[str]
    left: list[str]


def match_list(entries: list[tuple[list[str], str]], files: list[str] | None) -> ListMatch:
    """#1526: which commands of the umbrella's test list the changed `files` need. Unknown files match nothing."""
    runs: list[str] = []
    matched: set[str] = set()
    for paths, run in entries:
        hit = [f for f in files or [] if matches_paths(f, paths)]
        matched.update(hit)
        if hit and run not in runs:
            runs.append(run)
    left = [f for f in (files or []) if f not in matched]
    return ListMatch(runs, sorted(matched), left)


def _subshell(run: str) -> str:
    # `((` starts arithmetic in bash: a command that begins with `(` gets spaces
    return f"( {run} )" if run.startswith("(") else f"({run})"


def listed_commands(match: ListMatch) -> list[tt.ShellCommand]:
    """#1526: the commands of the list as the merge stage runs them, one each, in a subshell at the worktree root."""
    return [tt.ShellCommand(cwd="", command=_subshell(r), listed=True) for r in match.runs]


def with_listed(plan: LocalPlan, match: ListMatch, base_command: str | None, quarantined: list[str] | None = None,
                root: Path | None = None) -> LocalPlan:
    """#1526: `plan` (for the files the list did not match) behind the commands of the list. When the rest says
    "everything" the repo's whole command follows the list; when nothing is left the list runs alone."""
    listed = tuple(_subshell(r) for r in match.runs)
    n = len(match.matched)
    note = f"Ran the listed command{'s' if len(listed) != 1 else ''} for {n} changed file{'s' if n != 1 else ''}"
    parts = list(listed)
    rest = plan.env_cmd
    if plan.mode == "everything":
        rest = tt.whole_command(base_command, quarantined, root=root, progress=True) if base_command else None
        if rest:
            note += f"; the rest runs everything: {plan.reason}"
        else:
            note += f"; no other test ran: {'the repo has no test command' if not base_command else plan.reason}"
    elif plan.mode in ("narrowed", "mapped") and plan.env_cmd:
        note += f"; {plan.note}" if plan.note else ""
    if rest:
        from . import umbrella_contract

        if umbrella_contract.split_and(rest) is None:
            # `a; b` or `a || b` after `&&` would let the last part decide the result: its own subshell
            rest = f"({rest}\n)" if ("\n" in rest or "#" in rest) else _subshell(rest)
        parts.append(rest)
    return replace(plan, mode="narrowed", env_cmd=" && ".join(parts), listed=listed, note=note)
