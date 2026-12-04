"""The tests an agent ran, and when the Run tests check may trust them (issue #395, docs/repo-knowledge.md, "Reusing the
Coder's tests").

The pytest plugin in `agent_tests_plugin/` writes `<run dir>/agent-tests/<n>.json` for every pytest session an agent
starts in the worktree, with the tree hash of the worktree at the start and at the end. A test file counts as already
passed on the code being checked only when a session that started and ended on exactly that tree ran all its tests and
none failed. Pure functions; no I/O besides reading the session files."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import targeted_tests

DIR_NAME = "agent-tests"
DIR_ENV = "MIFAL_AGENT_TESTS_DIR"
ROOT_ENV = "MIFAL_AGENT_TESTS_ROOT"
PLUGIN_NAME = "mifal_agent_tests"
_PLUGIN_DIR = Path(__file__).with_name("agent_tests_plugin")


@dataclass(frozen=True)
class Reused:
    file: str
    #: the session file number (`agent-tests/<n>.json`)
    session: int
    tree: str


def plugin_env(base: dict[str, str], tests_dir: Path, root: Path) -> dict[str, str]:
    """The env that makes pytest record its sessions: the plugin on `PYTHONPATH` and `-p mifal_agent_tests` appended to the
    repo's own `PYTEST_ADDOPTS` (never replaced), and where to write and which worktree to hash."""
    out = {DIR_ENV: str(tests_dir), ROOT_ENV: str(root)}
    own_path = base.get("PYTHONPATH") or os.environ.get("PYTHONPATH")
    out["PYTHONPATH"] = os.pathsep.join([str(_PLUGIN_DIR)] + ([own_path] if own_path else []))
    opts = base.get("PYTEST_ADDOPTS") or os.environ.get("PYTEST_ADDOPTS", "")
    if f"-p {PLUGIN_NAME}" not in opts:
        out["PYTEST_ADDOPTS"] = f"{opts} -p {PLUGIN_NAME}".strip()
    return out


def load_sessions(tests_dir: Path) -> list[dict[str, Any]]:
    """The readable session files of `tests_dir`, oldest first, each with its number as `id`. Anything missing,
    unreadable or malformed is skipped."""
    out: list[dict[str, Any]] = []
    try:
        names = [p for p in tests_dir.iterdir() if p.suffix == ".json" and p.stem.isdigit()]
    except OSError:
        return out
    for p in sorted(names, key=lambda p: int(p.stem)):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("files"), dict):
            out.append({**data, "id": int(p.stem)})
    return out


def _count(files: dict[str, Any], name: str, key: str) -> int:
    v = (files.get(name) or {}).get(key, 0) if isinstance(files.get(name), dict) else 0
    return v if isinstance(v, int) and not isinstance(v, bool) else 0


def reusable(sessions: list[dict[str, Any]], tree_now: str, selected: list[str], quarantined: list[str] | None = None,
             ) -> list[Reused]:
    """The files of `selected` that passed fully on the tree `tree_now`, each with the latest session that shows it.

    A session counts only when its tree at the start and at the end both equal `tree_now` and it is not `unstable`. A
    file is reused when such a session ran it with no failure or error and no deselected test, passed at least one test,
    and the session was not a partial run (`-k`, node ids, a stop at the first failure). Any failure of the file in any
    session on this tree rules it out, even when a later session passed. A file with a quarantined test is never reused:
    the check deselects those tests itself."""
    on_tree = [s for s in sessions
               if tree_now and s.get("tree_start") == tree_now and s.get("tree_end") == tree_now and not s.get("unstable")]
    out: list[Reused] = []
    for name in selected:
        if targeted_tests.quarantined_in(quarantined or [], [name]):
            continue
        if any(_count(s["files"], name, "failed") or _count(s["files"], name, "errors") for s in on_tree):
            continue
        best: int | None = None
        for s in on_tree:
            if s.get("partial") or s.get("stopped") or _count(s["files"], name, "deselected"):
                continue
            if _count(s["files"], name, "passed") >= 1 and isinstance(s.get("id"), int):
                best = s["id"] if best is None else max(best, s["id"])
        if best is not None:
            out.append(Reused(name, best, tree_now))
    return out
