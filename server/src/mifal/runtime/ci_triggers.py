"""Which of a repo's workflows run for a pull request into a given base branch (#954).

GitHub starts a `pull_request` workflow only when the PR's base matches its `branches` filter (and not its
`branches-ignore`). A repo whose CI filters on `[main]` gets no CI for a PR into `mifal/umbrella-N`. Pure: reads the
`.github/workflows/*.yml` files it is given, never the network.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

_PR_EVENTS = ("pull_request", "pull_request_target")


@dataclass(frozen=True)
class PrTrigger:
    """A workflow file with a pull_request trigger and its branch filters (empty = no filter)."""

    file: str
    branches: tuple[str, ...] = field(default=())
    branches_ignore: tuple[str, ...] = field(default=())


def _glob(pattern: str) -> re.Pattern[str]:
    """A GitHub filter pattern as a regex: `*` stops at `/`, `**` does not, `?` is one character, `[...]` a class."""
    out, i = "", 0
    while i < len(pattern):
        c = pattern[i]
        if c == "*":
            if pattern[i:i + 2] == "**":
                out += ".*"
                i += 1
            else:
                out += "[^/]*"
        elif c == "?":
            out += "[^/]"
        elif c == "[" and "]" in pattern[i + 1:]:
            end = pattern.index("]", i + 1)
            out += "[" + pattern[i + 1:end].replace("\\", "\\\\") + "]"
            i = end
        else:
            out += re.escape(c)
        i += 1
    return re.compile(out + r"\Z")


def branch_matches(patterns: tuple[str, ...] | list[str], base: str) -> bool:
    """Whether `base` matches the filter: patterns apply in order, a `!` pattern removes what it matches."""
    matched = False
    for p in patterns:
        if p.startswith("!"):
            if matched and _glob(p[1:]).match(base):
                matched = False
        elif _glob(p).match(base):
            matched = True
    return matched


def _names(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,)
    if isinstance(value, list):
        return tuple(str(v) for v in value)
    return ()


def _triggers_of(doc: Any, file: str) -> list[PrTrigger]:
    if not isinstance(doc, dict):
        return []
    on = doc["on"] if "on" in doc else doc.get(True)  # YAML reads the key `on` as True
    if isinstance(on, str):
        on = [on]
    if isinstance(on, list):
        return [PrTrigger(file)] if any(e in _PR_EVENTS for e in on) else []
    if not isinstance(on, dict):
        return []
    out = []
    for event in _PR_EVENTS:
        if event in on:
            conf = on[event] if isinstance(on[event], dict) else {}
            out.append(PrTrigger(file, _names(conf.get("branches")), _names(conf.get("branches-ignore"))))
            break
    return out


def pr_workflows(workflows_dir: Path) -> list[PrTrigger]:
    """The workflow files under `workflows_dir` that run on pull requests. Unreadable or malformed files are skipped."""
    if not workflows_dir.is_dir():
        return []
    out: list[PrTrigger] = []
    for path in sorted([*workflows_dir.glob("*.yml"), *workflows_dir.glob("*.yaml")]):
        try:
            doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            continue
        out.extend(_triggers_of(doc, path.name))
    return out


def covers(trigger: PrTrigger, base: str) -> bool:
    """Whether this workflow runs for a PR into `base`."""
    if trigger.branches and not branch_matches(trigger.branches, base):
        return False
    return not (trigger.branches_ignore and branch_matches(trigger.branches_ignore, base))


def uncovered_note(triggers: list[PrTrigger], base: str) -> str | None:
    """The reason no workflow runs for a PR into `base`, or None when one does (or no workflow runs on PRs at all)."""
    if not triggers or any(covers(t, base) for t in triggers):
        return None
    parts = []
    for t in triggers:
        shown = ", ".join(f"`{b}`" for b in t.branches) if t.branches else f"all but {', '.join(f'`{b}`' for b in t.branches_ignore)}"
        parts.append(f"`{t.file}` runs on pull requests to {shown} only")
    return f"{'; '.join(parts)}; this PR targets `{base}`"


def run_as_one_warning(workflows_dir: Path, umbrella: int) -> str | None:
    """The warning for "Run as one": CI would not run on the PRs into `mifal/umbrella-N`. None when it would."""
    base = f"mifal/umbrella-{umbrella}"
    triggers = pr_workflows(workflows_dir)
    if triggers and any(covers(t, base) for t in triggers):
        return None
    if not triggers:
        return f"CI won't run on PRs into {base}: no workflow runs on pull requests"
    files = ", ".join(dict.fromkeys(t.file for t in triggers))
    return f"CI won't run on PRs into {base}: add it to the pull_request branches of {files}"
