"""The Safety net check and "net first" decisions as pure functions (docs/safety-net.md, "Check step and net first").

The runtime nodes (`runtime/net_node.py`, `runtime/net_first_node.py`) gather the facts (the diff, the scanned surfaces, a
harness run) and call these; nothing here touches git, the network or a clock, so tests drive it with plain values."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from .net_surface import TAG
from .schemas import BehaviorChange, NetCheckReport

BEHAVIOR_DIR = "behavior-changes"  # <net folder>/behavior-changes/<issue>.md
REACH_FILE = "reach.json"  # <net folder>/reach.json: {scenario: {"files": [...], "surfaces": [...]}}
SCENARIO_SUFFIX = ".spec.ts"
_NOTE = re.compile(r"^\s*[-*]\s+`?([^`:]+?)`?\s*:\s*(.+?)\s*$")


def is_refactor(labels: list[str], title: str = "", plan_title: str = "", risk_note: str = "") -> bool:
    """A refactor ticket: the `refactor` label, or a title / plan title / risk note that starts with "refactor"."""
    if any(label.strip().lower() == "refactor" for label in labels):
        return True
    return any(text.strip().lower().startswith("refactor") for text in (title, plan_title, risk_note))


def in_folder(path: str, folder: str) -> bool:
    return path.startswith(folder.rstrip("/") + "/")


def in_checked_folder(path: str, folders: list[str]) -> bool:
    """A file is judged for new surfaces when no folders are set (the whole repo) or it is under one of them."""
    clean = [f.strip().strip("/") for f in folders if f.strip().strip("/")]
    return not clean or any(path == f or path.startswith(f + "/") for f in clean)


def scenario_surfaces(folder: Path) -> dict[str, set[str]]:
    """Scenario file (relative to the net folder) -> the surfaces it tags."""
    out: dict[str, set[str]] = {}
    if folder.is_dir():
        for f in sorted(folder.rglob(f"*{SCENARIO_SUFFIX}")):
            try:
                out[f.relative_to(folder).as_posix()] = set(
                    TAG.findall(f.read_text(encoding="utf-8", errors="ignore")))
            except OSError:
                continue
    return out


def read_reach(text: str) -> dict[str, dict[str, list[str]]]:
    """The recorded reach per scenario, parsed from the file's text as of the base commit (the Coder's worktree copy is not
    trusted); `{}` when none was recorded or it is not readable (the check then falls back to the surface tags)."""
    try:
        raw = json.loads(text)
    except ValueError:
        return {}
    if not isinstance(raw, dict):
        return {}
    return {
        str(k): {"files": [str(x) for x in v.get("files", [])], "surfaces": [str(x) for x in v.get("surfaces", [])]}
        for k, v in raw.items() if isinstance(v, dict)
    }


def affected_scenarios(
    changed_files: list[str], changed_surfaces: set[str], tags: dict[str, set[str]], reach: dict[str, dict[str, list[str]]],
) -> tuple[list[str], str]:
    """(the scenarios to run, why the whole suite runs instead: "" when the reach or tags picked them).

    A scenario is affected when its recorded reach contains a changed file or surface, or it tags a changed surface. Once a
    reach is recorded, a scenario with no entry of its own always runs (it was added or failed to record since: its reach is
    not known). With no recorded reach and no tag match the whole suite runs: the check never silently runs nothing."""
    changed = set(changed_files)
    hit = {
        s for s in tags
        if (r := reach.get(s)) is not None and (changed & set(r["files"]) or changed_surfaces & set(r["surfaces"]))
        or changed_surfaces & tags[s]
        or (bool(reach) and s not in reach)
    }
    if hit:
        return sorted(hit), ""
    return sorted(tags), "no recorded reach or surface tag matches the change: the whole suite ran"


def new_surfaces(head: set[str], base: set[str], tagged: set[str]) -> list[str]:
    """Surfaces the change adds (in the changed files now, not before) that no scenario tags."""
    return sorted((head - base) - tagged)


def parse_notes(text: str) -> list[BehaviorChange]:
    """`- <scenario file>: <why>` lines of a behavior-change note."""
    out: list[BehaviorChange] = []
    for line in text.splitlines():
        m = _NOTE.match(line)
        if m:
            out.append(BehaviorChange(scenario=m.group(1).strip(), reason=m.group(2).strip()))
    return out


def read_notes(folder: Path, issue: int) -> list[BehaviorChange]:
    try:
        return parse_notes((folder / BEHAVIOR_DIR / f"{issue}.md").read_text(encoding="utf-8"))
    except OSError:
        return []


def changed_scenarios(diff: list[tuple[str, str]], folder: str) -> list[str]:
    """Scenario files the change modifies or deletes (a new one is fine), as `<folder>`-relative paths."""
    prefix = folder.rstrip("/") + "/"
    return sorted(
        p[len(prefix):] for status, p in diff
        if in_folder(p, folder) and p.endswith(SCENARIO_SUFFIX) and status[:1] in ("M", "D", "R")
    )


def frozen_violations(diff: list[tuple[str, str]], folder: str) -> list[str]:
    """Every file of the net folder the change touches (a net-first ticket may touch none)."""
    return sorted(p for _s, p in diff if in_folder(p, folder))


def judge(
    *, affected: list[str], fallback: str, failed: list[str], new: list[str], changed: list[str],
    notes: list[BehaviorChange], frozen: list[str],
) -> NetCheckReport:
    """The verdict. It fails when an affected scenario failed, a new surface has no scenario, a scenario changed with no
    note, or (net first) the net folder was touched."""
    noted = {n.scenario.removeprefix("./") for n in notes}
    stated = [n for n in notes if _matches(n.scenario, changed)]
    unexplained = [c for c in changed if not any(_same(c, n) for n in noted)]
    bad = bool(failed or new or unexplained or frozen)
    return NetCheckReport(
        status="fail" if bad else "pass", affected=affected, broken=sorted(failed), new_surfaces=new,
        behavior_changes=stated, unexplained=unexplained, frozen_violations=frozen, fallback=fallback,
    )


def _same(changed: str, note: str) -> bool:
    return changed == note or changed.endswith("/" + note) or note.endswith("/" + changed)


def _matches(note: str, changed: list[str]) -> bool:
    return any(_same(c, note.removeprefix("./")) for c in changed)


def summary(r: NetCheckReport) -> str:
    """One line for the step; a failure names which of the causes it is, so the Coder reads it like a failed test."""
    if r.frozen_violations:
        return f"The net is frozen for this ticket: {', '.join(r.frozen_violations[:3])}{_more(r.frozen_violations, 3)} changed"
    if r.broken:
        return f"A scenario broke: {', '.join(r.broken[:3])}{_more(r.broken, 3)}"
    if r.new_surfaces:
        return f"A new surface has no scenario: {', '.join(r.new_surfaces[:3])}{_more(r.new_surfaces, 3)}"
    if r.unexplained:
        return f"A scenario changed without a behavior-change note: {', '.join(r.unexplained[:3])}{_more(r.unexplained, 3)}"
    n = len(r.affected)
    base = f"{n} scenario{'s' if n != 1 else ''} passed"
    if r.behavior_changes:
        k = len(r.behavior_changes)
        base += f"; behavior change noted ({k} scenario{'s' if k != 1 else ''} updated)"
    return base


def _more(items: list[str], shown: int) -> str:
    return f" +{len(items) - shown} more" if len(items) > shown else ""


_FAILED_LINE = re.compile(r"([\w@./-]+\.spec\.ts):\d+")


def failed_from_output(output: str, affected: list[str]) -> list[str]:
    """The affected scenarios named in a failing harness run's output; all of them when it names none (a crash)."""
    named = {m.group(1) for m in _FAILED_LINE.finditer(output)}
    found = [a for a in affected if any(_same(a, n) for n in named)]
    return found or list(affected)


def covers(scope: str, paths: list[str], area: str, files: list[str]) -> bool:
    """Does a net of this scope pin the files a refactor plan names? A repo net covers all, a paths or area net the files
    under its paths or area."""
    if scope == "repo":
        return True
    roots = [p.rstrip("/") for p in (paths if scope == "paths" else [area]) if p.strip()]
    return bool(files) and all(any(f == r or f.startswith(r + "/") for r in roots) for f in files)


def area_of(files: list[str]) -> str:
    """The directory the plan's files share ("" when they share none: the net is then built for the paths)."""
    dirs = [os.path.dirname(f.rstrip("/*")) for f in files]
    return os.path.commonpath(dirs) if dirs and all(dirs) else ""


def brief_section(role: str, folder_path: Path, folder: str, issue: int, frozen: bool) -> str:
    """`## Safety net` of a brief: the Coder's rules, or the behavior-change notes the reviewers must check. "" when the
    repo has no scenarios (no net) or the role is neither."""
    if role not in ("coder", "reviewer") or not scenario_surfaces(folder_path):
        return ""
    note = f"{folder.rstrip('/')}/{BEHAVIOR_DIR}/{issue}.md"
    if role == "coder":
        rules = [
            "## Safety net",
            "",
            f"This repo has a safety net of black-box scenarios under `{folder}`. The Safety net check runs the scenarios your change reaches.",
            "- A new surface (route, command, page, ...) needs a scenario that tags it with `@surface:<id>`.",
            f"- Change a scenario only when the behavior changes on purpose, and say so in `{note}`: one bullet per changed scenario, `- <scenario file>: <why>`. A changed scenario without a note fails the check.",
        ]
        if frozen:
            rules.append(f"- The net is frozen for this ticket: do not touch anything under `{folder}`; the check fails if you do.")
        return "\n".join(rules)
    notes = read_notes(folder_path, issue)
    if not notes:
        return ""
    lines = ["## Behavior changes", "", "The Coder changed these scenarios on purpose. The Spec review marks a change whose reason does not follow from the ticket as **blocking**."]
    lines += [f"- `{n.scenario}`: {n.reason}" for n in notes]
    return "\n".join(lines)
