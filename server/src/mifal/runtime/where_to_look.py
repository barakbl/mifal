"""Issue #249 "Where to look": the Coder's handover, and the lists the runtime computes from the run's diff.

Everything here is pure: no agent, no git, no files. The executor feeds it the diff (`git diff --name-status`), the
plan's `files` and the Coder steps; the PR text and the reviewers' brief render the result.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from pathlib import PurePosixPath
from typing import Any

from ..schemas.decisions import DecisionChange
from ..schemas.umbrella_contract import ContractChange
from ..schemas.runs import Handoff, RoundNotes, StepRecord, Stub, TestChange, WhereToLook
from .brief import _LOCKFILES

#: the Coder's optional handover: a fenced block `mifal-handoff` holding {"deviations": [...], "unsure": [...]}
_BLOCK_RE = re.compile(r"```mifal-handoff[ \t]*\r?\n(.*?)```", re.DOTALL)
MAX_ITEMS = 12
MAX_ITEM_CHARS = 400
MAX_LISTED_FILES = 200

MARK_START = "<!-- mifal:where-to-look -->"
MARK_END = "<!-- /mifal:where-to-look -->"
INSIDE_PLAN = "The change stays inside the plan."
NO_PLAN_FILES = "The plan named no files, so changes cannot be checked against it."


def _items(value: object) -> list[str] | None:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        return None
    out = [" ".join(v.split())[:MAX_ITEM_CHARS] for v in value if v.strip()]
    return out[:MAX_ITEMS]


def _deviations(value: object) -> tuple[list[str], dict[str, str]] | None:
    """The deviations: a plain string (affects nothing) or `{text, affects_criterion}` (#740). None = a wrong shape."""
    if value is None:
        return [], {}
    if not isinstance(value, list):
        return None
    texts: list[str] = []
    affects: dict[str, str] = {}
    for raw in value:
        criterion: object = None
        if isinstance(raw, dict):
            text, criterion = raw.get("text"), raw.get("affects_criterion")
        else:
            text = raw
        if not isinstance(text, str):
            return None
        text = " ".join(text.split())[:MAX_ITEM_CHARS]
        if not text:
            continue
        texts.append(text)
        if isinstance(criterion, int) and not isinstance(criterion, bool):
            criterion = str(criterion)
        if isinstance(criterion, str) and criterion.strip():
            affects[text] = " ".join(criterion.split())[:MAX_ITEM_CHARS]
    kept = texts[:MAX_ITEMS]
    return kept, {t: c for t, c in affects.items() if t in kept}


def _stubs(value: object) -> list[Stub]:
    """The well-formed stubs of the handover; a bad entry is dropped, not an error."""
    if not isinstance(value, list):
        return []
    out: list[Stub] = []
    for raw in value:
        if not isinstance(raw, dict):
            continue
        file, what, waits = raw.get("file"), raw.get("what"), raw.get("waits_on")
        if isinstance(waits, str) and waits.strip().lstrip("#").isdigit():
            waits = int(waits.strip().lstrip("#"))
        line = raw.get("line")
        if (
            not isinstance(file, str) or not file.strip() or not isinstance(what, str) or not what.strip()
            or isinstance(waits, bool) or not isinstance(waits, int) or waits <= 0
        ):
            continue
        out.append(Stub(
            file=file.strip()[:MAX_ITEM_CHARS], waits_on=waits, what=" ".join(what.split())[:MAX_ITEM_CHARS],
            line=line if isinstance(line, int) and not isinstance(line, bool) and line > 0 else None,
            requirement=(raw.get("requirement").strip()[:40] or None) if isinstance(raw.get("requirement"), str) else None,
        ))
    return out[:MAX_ITEMS]


def _decision_changes(value: object) -> list[DecisionChange]:
    """The well-formed decision changes of the handover (issue #621); a bad entry is dropped."""
    if not isinstance(value, list):
        return []
    out: list[DecisionChange] = []
    for raw in value:
        if not isinstance(raw, dict):
            continue
        did, new, why = raw.get("id"), raw.get("new_choice"), raw.get("why", "")
        if not isinstance(did, str) or not did.strip() or not isinstance(new, str) or not new.strip():
            continue
        out.append(DecisionChange(
            id=did.strip()[:MAX_ITEM_CHARS], new_choice=" ".join(new.split())[:MAX_ITEM_CHARS],
            why=" ".join(why.split())[:MAX_ITEM_CHARS] if isinstance(why, str) else "",
        ))
    return out[:MAX_ITEMS]


def _contract_changes(raw: Any) -> list[ContractChange]:
    """#1527: the asks to change a promise; an entry of the wrong shape is dropped."""
    out: list[ContractChange] = []
    for item in raw if isinstance(raw, list) else []:
        try:
            out.append(ContractChange.model_validate(item))
        except ValueError:
            continue
    return out


def parse_handoff(text: str) -> Handoff | None:
    """The Coder's handover from its final answer, or None. Never raises: no block, bad JSON, a wrong shape or an
    empty block all give None, and the text stays as it is (the block is then shown as plain text)."""
    blocks = _BLOCK_RE.findall(text or "")
    if not blocks:
        return None
    try:
        data = json.loads(blocks[-1])
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    parsed, unsure = _deviations(data.get("deviations")), _items(data.get("unsure"))
    stubs = _stubs(data.get("stubs"))
    changes = _decision_changes(data.get("decision_changes"))
    if parsed is None or unsure is None:
        return None
    deviations, affects = parsed
    asks = _contract_changes(data.get("contract_changes"))
    if not (deviations or unsure or stubs or changes or asks):
        return None
    return Handoff(deviations=deviations, unsure=unsure, deviation_affects=affects, stubs=stubs, decision_changes=changes,
                   contract_changes=asks)


# ---- globs ---------------------------------------------------------------------------------


def _glob_regex(pattern: str) -> re.Pattern[str]:
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        else:
            c = pattern[i]
            out += "[^/]*" if c == "*" else "[^/]" if c == "?" else re.escape(c)
            i += 1
    return re.compile(out)


def _clean(pattern: str) -> str:
    p = pattern.strip().strip("`").replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p.lstrip("/")


def covers(patterns: Iterable[str], path: str) -> bool:
    """Whether one of the paths or globs names `path`. A directory (with or without a trailing slash) covers what is
    under it; a glob without a slash (`*.py`) matches the file name anywhere."""
    ancestors = [str(p) for p in PurePosixPath(path).parents if str(p) != "."]
    for raw in patterns:
        pat = _clean(raw)
        if not pat:
            continue
        if pat.endswith("/"):
            if path.startswith(pat):
                return True
            continue
        rx = _glob_regex(pat)
        if rx.fullmatch(path) or any(rx.fullmatch(a) for a in ancestors):
            return True
        if "/" not in pat and ("*" in pat or "?" in pat) and rx.fullmatch(PurePosixPath(path).name):
            return True
    return False


# ---- shared files and tests ------------------------------------------------------------------

_CI_PREFIXES = (".github/workflows/", ".circleci/", ".buildkite/", ".gitlab/ci/")
_CI_NAMES = frozenset({".gitlab-ci.yml", "Jenkinsfile", "azure-pipelines.yml", "bitbucket-pipelines.yml", ".travis.yml"})
_MANIFESTS = frozenset({
    "pyproject.toml", "setup.py", "setup.cfg", "Pipfile", "package.json", "Cargo.toml", "go.mod", "Gemfile",
    "composer.json", "pom.xml", "build.gradle", "build.gradle.kts", "Package.swift", "mix.exs",
})
_REQUIREMENTS_RE = re.compile(r"^requirements[^/]*\.(?:txt|in)$")
_TEST_DIRS = frozenset({"tests", "test", "__tests__", "e2e", "spec", "specs"})
_TEST_NAME_RE = re.compile(r"^(?:test_.+|.+_test\.[A-Za-z]+|.+\.(?:test|spec)\.[A-Za-z]+)$")


def is_shared(path: str, shared_globs: Iterable[str] = ()) -> bool:
    name = PurePosixPath(path).name
    return (
        path.startswith(_CI_PREFIXES) or name in _CI_NAMES or name in _MANIFESTS or name in _LOCKFILES
        or _REQUIREMENTS_RE.match(name) is not None or covers(shared_globs, path)
    )


def is_test_file(path: str) -> bool:
    p = PurePosixPath(path)
    return _TEST_NAME_RE.match(p.name) is not None or any(part in _TEST_DIRS for part in p.parts[:-1])


# ---- the block -----------------------------------------------------------------------------


_DIFF_HEADER_RE = re.compile(r"^diff --git a/.+ b/(.+)$", re.MULTILINE)


def patch_files(patch: str) -> list[str]:
    """The (new) paths a unified diff touches."""
    return _DIFF_HEADER_RE.findall(patch or "")


def build_where_to_look(
    plan_files: list[str] | None, name_status: list[tuple[str, str, str | None]], shared_globs: Iterable[str],
    rounds: list[RoundNotes], diff_step: str | None, file_steps: dict[str, str] | None = None,
) -> WhereToLook:
    """The block for the whole run: `name_status` is the run's diff against the base ((status, path, old path))."""
    paths = [p for _, p, _ in name_status]
    outside = None if plan_files is None else [p for p in paths if not covers(plan_files, p)][:MAX_LISTED_FILES]
    shared = [p for p in paths if is_shared(p, shared_globs)][:MAX_LISTED_FILES]
    removed = [
        TestChange(path=p, status="D" if st == "D" else "R", old_path=old)
        for st, p, old in name_status
        if st in ("D", "R") and is_test_file(old or p)
    ][:MAX_LISTED_FILES]
    listed = set(outside or []) | set(shared) | {t.path for t in removed}
    steps = {p: s for p, s in (file_steps or {}).items() if p in listed}
    return WhereToLook(
        outside_plan=outside, shared=shared, tests_removed=removed, rounds=rounds, diff_step=diff_step, file_steps=steps,
    )


def round_notes(steps: list[StepRecord]) -> list[RoundNotes]:
    """The handover of every Coder step that gave one, with the step's round (its place among the Coder steps)."""
    ordered = sorted((s for s in steps if s.role == "coder" and s.node_type == "agent"), key=lambda s: s.index)
    return [
        RoundNotes(
            round=n, step=s.id, deviations=s.handoff.deviations, unsure=s.handoff.unsure,
            deviation_affects=s.handoff.deviation_affects, stubs=s.handoff.stubs,
        )
        for n, s in enumerate(ordered, 1)
        if s.handoff is not None and (s.handoff.deviations or s.handoff.unsure or s.handoff.stubs)
    ]


def _code(path: str) -> str:
    return f"`{path.replace('`', '')}`"


def render_markdown(w: WhereToLook, *, markers: bool = True) -> str:
    """The block as Markdown (the top of the PR text, and the reviewers' brief)."""
    out = ["## Where to look", ""]
    quiet = not (w.outside_plan or w.shared or w.tests_removed or w.rounds)
    if quiet and w.outside_plan is not None:
        out += [INSIDE_PLAN, ""]
    else:
        if w.outside_plan is None:
            out += [NO_PLAN_FILES, ""]
        elif w.outside_plan:
            out += ["**Changed files the plan did not name**", ""] + [f"- {_code(p)}" for p in w.outside_plan] + [""]
        if w.shared:
            out += ["**Shared files changed** (CI, dependencies, lockfiles, files the repo marks as shared)", ""]
            out += [f"- {_code(p)}" for p in w.shared] + [""]
        if w.tests_removed:
            out += ["**Test files deleted or renamed**", ""]
            out += [
                f"- {_code(t.path)} (deleted)" if t.status == "D" else f"- {_code(t.old_path or '?')} → {_code(t.path)}"
                for t in w.tests_removed
            ] + [""]
        many = len(w.rounds) > 1
        for kind, title in (("deviations", "Deviations"), ("unsure", "Not verified")):
            if any(getattr(r, kind) for r in w.rounds):
                out += [f"**{title}**", ""]
                for r in w.rounds:
                    for item in getattr(r, kind):
                        crit = r.deviation_affects.get(item) if kind == "deviations" else None
                        out.append(f"- {f'Round {r.round}: ' if many else ''}{item}{f' (affects: {crit})' if crit else ''}")
                out.append("")
        stubs = [s for r in w.rounds for s in r.stubs]
        if stubs:
            out += ["**Declared stubs** (stand-ins that wait on another ticket)", ""]
            out += [
                f"- {_code(s.file + (f':{s.line}' if s.line else ''))} waits on #{s.waits_on}: {s.what}"
                + (f" (requirement {s.requirement}, declared by the Coder)" if s.requirement else "") for s in stubs
            ] + [""]
    if markers:
        return "\n".join([MARK_START, *out, MARK_END, ""])
    return "\n".join(out)


def replace_block(body: str, block: str) -> str:
    """`body` with its marked block replaced by `block`; a body without the block gets it after its first line."""
    start, end = body.find(MARK_START), body.find(MARK_END)
    if start != -1 and end > start:
        return body[:start] + block.rstrip("\n") + body[end + len(MARK_END):]
    first, _, rest = body.partition("\n")
    return first + "\n\n" + block + "\n" + rest.lstrip("\n")
