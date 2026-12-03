"""The test map in use (#255, docs/ci.md "Test map"): fetch the `test-map` artifact of the base branch, keep the last five
under `.mifal/context/testmap/<commit>.json`, decide whether a map is fresh enough, and select the server test files a
change touches. Every doubt is "run everything": the full suite still runs in the PR's CI.

`select` and `parse` are pure. `refresh` and `store` touch the context folder; `usable` asks git."""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import time
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from ..schemas.settings import DEFAULT_TEST_MAP_GLOBAL_FILES
from . import targeted_tests as tt
from .ports import GitError

log = logging.getLogger(__name__)

ARTIFACT = "test-map"
KEEP = 5
MAX_COMMITS_BEHIND = 50
MAX_AGE_S = 3 * 86400
MAX_SHARE = 0.6
REFRESH_EVERY_S = 300.0
_SHA = re.compile(r"^[0-9a-f]{7,64}$")
_last_refresh: dict[tuple[str, str], float] = {}


@dataclass(frozen=True)
class CoverageMap:
    commit: str
    generated_at: str
    #: test file -> the source files in which a line ran during the tests of that file
    tests: dict[str, list[str]]

    @property
    def short(self) -> str:
        return self.commit[:7]

    @property
    def test_prefix(self) -> str:
        return _common_dir(self.tests)

    @property
    def source_prefix(self) -> str:
        return _common_dir({s for srcs in self.tests.values() for s in srcs})

    @property
    def root_dir(self) -> str:
        """The directory of the Python project (`server/`): what comes before the tests folder; "" at the repo root."""
        parts = self.test_prefix.strip("/").split("/")
        for i, part in enumerate(parts):
            if part in ("tests", "test"):
                return "/".join(parts[:i]) + "/" if i else ""
        return "/".join(parts[:-1]) + "/" if len(parts) > 1 else ""


def _common_dir(paths: Collection[str]) -> str:
    dirs = [p.rsplit("/", 1)[0].split("/") if "/" in p else [] for p in paths]
    if not dirs:
        return ""
    common = dirs[0]
    for d in dirs[1:]:
        n = 0
        while n < min(len(common), len(d)) and common[n] == d[n]:
            n += 1
        common = common[:n]
    return "/".join(common) + "/" if common else ""


@dataclass(frozen=True)
class MapSelection:
    #: the test files to run (sorted); empty when `everything` is set
    tests: list[str] = field(default_factory=list)
    #: why everything runs; None when the selection is the answer
    everything: str | None = None
    #: the share of the test files that were selected (0..1)
    share: float = 0.0
    #: the number of test files the selection is taken from
    total: int = 0


def parse(text: str) -> CoverageMap | None:
    """The map in `text`; None for anything that is not a version 1 map."""
    try:
        raw = json.loads(text)
    except ValueError:
        return None
    if not isinstance(raw, dict) or raw.get("version") != 1:
        return None
    commit, tests = raw.get("commit"), raw.get("tests")
    if not isinstance(commit, str) or not _SHA.match(commit) or not isinstance(tests, dict) or not tests:
        return None
    out: dict[str, list[str]] = {}
    for name, srcs in tests.items():
        if not isinstance(name, str) or not isinstance(srcs, list) or not all(isinstance(s, str) for s in srcs):
            return None
        out[name] = list(srcs)
    return CoverageMap(commit=commit, generated_at=str(raw.get("generated_at") or ""), tests=out)


# ---- storage -----------------------------------------------------------------------------------------


def _dir(ctx_dir: Path) -> Path:
    return ctx_dir / "testmap"


def store(ctx_dir: Path, text: str, commit: str) -> Path:
    """Write the map atomically as `<ctx_dir>/testmap/<commit>.json` and keep the five newest files."""
    if not _SHA.match(commit):
        raise ValueError(f"not a commit: {commit!r}")
    d = _dir(ctx_dir)
    d.mkdir(parents=True, exist_ok=True)
    target = d / f"{commit}.json"
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    files = sorted(d.glob("*.json"), key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
    for old in files[KEEP:]:
        old.unlink(missing_ok=True)
    return target


def stored(ctx_dir: Path) -> list[CoverageMap]:
    """The stored maps, newest first."""
    d = _dir(ctx_dir)
    if not d.is_dir():
        return []
    out: list[CoverageMap] = []
    for p in sorted(d.glob("*.json"), key=lambda p: (p.stat().st_mtime, p.name), reverse=True):
        try:
            tm = parse(p.read_text(encoding="utf-8"))
        except OSError:
            continue
        if tm is not None and p.stem == tm.commit:
            out.append(tm)
    return out


def refresh(hub: Any, ctx_dir: Path, branch: str, now: float | None = None) -> None:
    """Download the newest `test-map` artifact of `branch` into the context folder. Never raises, and asks GitHub at most
    once per `REFRESH_EVERY_S` for a repo and branch (a busy board would otherwise spend its API quota on it)."""
    if hub is None:
        return
    t = time.monotonic() if now is None else now
    key = (str(ctx_dir), branch)
    last = _last_refresh.get(key)
    if last is not None and 0 <= t - last < REFRESH_EVERY_S:
        return
    _last_refresh[key] = t
    try:
        hit = hub.latest_run_report(branch, ARTIFACT)
        if hit is None:
            return
        _sha, text = hit
        tm = parse(text)
        if tm is None:
            log.info("the %s artifact of %s is not a usable map", ARTIFACT, branch)
            return
        if not (_dir(ctx_dir) / f"{tm.commit}.json").is_file():
            store(ctx_dir, text, tm.commit)
    except Exception as exc:  # noqa: BLE001 - a missing map only means "run everything"
        log.warning("could not fetch the test map of %s: %s", branch, exc)


def choose(ctx_dir: Path, base_sha: str, git: Any, cwd: Path) -> tuple[CoverageMap | None, str]:
    """`(map, "")` for the newest stored map that is fresh enough for `base_sha`; `(None, "")` when there is no map;
    `(None, reason)` when there are maps and none can be used."""
    maps = stored(ctx_dir)
    if not maps:
        return None, ""
    reason = ""
    for tm in maps:
        why = usable(tm, base_sha, git, cwd)
        if why is None:
            return tm, ""
        reason = reason or why
    return None, reason


def usable(tm: CoverageMap, base_sha: str, git: Any, cwd: Path, max_commits: int = MAX_COMMITS_BEHIND,
           max_age_s: int = MAX_AGE_S) -> str | None:
    """Why `tm` cannot be used for a run based on `base_sha`; None when it can."""
    short = tm.short
    try:
        if not git.is_ancestor(tm.commit, base_sha, cwd):
            return f"the test map ({short}) is not an ancestor of the base"
        behind = len(git.behind_commits(base_sha, tm.commit, cwd))
        if behind > max_commits:
            return f"the test map ({short}) is {behind} commits behind the base"
        age = git.commit_time(base_sha, cwd) - git.commit_time(tm.commit, cwd)
    except GitError as exc:
        log.info("test map %s cannot be compared with %s: %s", short, base_sha[:7], exc)
        return f"the test map ({short}) cannot be compared with the base"
    if age > max_age_s:
        return f"the test map ({short}) is {age // 86400} days behind the base"
    return None


# ---- selection ---------------------------------------------------------------------------------------


def _glob_re(pattern: str) -> re.Pattern[str]:
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif pattern[i] == "*":
            out += "[^/]*"
            i += 1
        elif pattern[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(pattern[i])
            i += 1
    return re.compile(out + r"\Z")


def matches_any(path: str, globs: Collection[str]) -> bool:
    """A glob without a `/` matches the file name at any depth; one with a `/` matches the whole path (`**` crosses
    directories)."""
    name = PurePosixPath(path).name
    for g in globs:
        g = g.strip()
        if not g:
            continue
        if "/" not in g:
            if _glob_re(g).match(name):
                return True
        elif _glob_re(g).match(path):
            return True
    return False


def default_globs() -> list[str]:
    return list(DEFAULT_TEST_MAP_GLOBAL_FILES)


def select(
    tm: CoverageMap, changed: list[str], previous_failed: list[str], existing_tests: Collection[str],
    is_global: Callable[[str], bool], import_fallback: Callable[[str], Collection[str]],
) -> MapSelection:
    """The Python test files to run for `changed`, or the reason to run everything.

    Always: the changed or new test files, the test files that failed in the previous attempt, and the test files whose
    list holds a changed source file. Everything: a file that affects every test, a changed source file that no list
    holds and the import rule finds nothing for, or a selection above `MAX_SHARE` of the test files. Files outside the
    Python project (web, docs, scripts) select nothing."""
    changed = sorted(set(changed))
    existing = {t for t in existing_tests if t.startswith(tm.test_prefix) and t.endswith(".py")} or set(tm.tests)
    for f in changed:
        if is_global(f):
            return MapSelection(everything=f"`{f}` changed", total=len(existing))
    root, test_prefix = tm.root_dir, tm.test_prefix
    picked: set[str] = set()
    # the test files the change adds or edits
    picked.update(f for f in changed if f in existing and tt.is_test_file(f))
    # the test files that failed in the previous attempt (a runner prints the path relative to where it ran)
    failed = {p.removeprefix("./") for p in previous_failed if p}
    picked.update(t for t in existing if any(t == p or t.endswith("/" + p) for p in failed))
    listed: dict[str, set[str]] = {}
    for test, srcs in tm.tests.items():
        if test in existing:
            for s in srcs:
                listed.setdefault(s, set()).add(test)
    for f in changed:
        if tt.is_test_file(f) or not f.startswith(root) or f.startswith(test_prefix):
            continue  # outside the Python project, or a test file or helper of it (handled above and by `is_global`)
        if f.endswith(".md"):
            continue
        hits = listed.get(f)
        if not hits:
            hits = {t for t in import_fallback(f) if t in existing}
        if not hits:
            return MapSelection(everything=f"`{f}` is in no test's list", total=len(existing))
        picked.update(hits)
    total = len(existing)
    share = len(picked) / total if total else 1.0
    if share > MAX_SHARE:
        return MapSelection(everything=f"the selection is {round(share * 100)}% of the test files", share=share,
                            total=total)
    return MapSelection(tests=sorted(picked), share=share, total=total)
