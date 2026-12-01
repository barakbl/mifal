"""Risk from the diff: scores a PR's risk from facts about its diff and sets it against the Planner's level.

Pure functions, no I/O (`facts_from_git` only calls the git port), so the rules are testable alone and the observe view
can score with rules that are not saved yet. The Planner reads the issue text, so a crafted issue can talk its way to
`low`; the diff cannot be talked. The effective level is the stricter of the two (docs/merge-stage.md)."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any

from .schemas import DiffFile, DiffReason, DiffRisk, EffectiveRisk, RiskLevel, RiskMode, RiskRules

ORDER: dict[str, int] = {"low": 0, "medium": 1, "high": 2}

#: files whose lines do not count towards the size thresholds (generated output and lockfiles)
GENERATED_GLOBS = (
    "**/*.lock", "**/*-lock.*", "**/*.lock.*", "**/go.sum", "**/dist/**", "**/*.min.js", "**/*.min.css",
    "**/*.snap", "**/__snapshots__/**", "**/*.map", "**/*.generated.*", "**/*_pb2.py", "**/*.pb.go",
)
#: a migration is a path that holds one (the Planner's `migration` flag is the other way in)
MIGRATION_GLOBS = ("**/migrations/**", "**/alembic/versions/**", "**/db/migrate/**")
TEST_GLOBS = (
    "**/test_*.py", "**/*_test.py", "**/*.test.*", "**/*.spec.*", "**/tests/**", "**/test/**", "**/__tests__/**",
    "**/*_test.go", "**/*Test.java", "**/*_spec.rb",
)

MAX_REASON_PATHS = 1


def max_level(*levels: str | None) -> RiskLevel:
    best = "low"
    for lvl in levels:
        if lvl in ORDER and ORDER[lvl] > ORDER[best]:
            best = lvl
    return best  # type: ignore[return-value]


@lru_cache(maxsize=512)
def _compile(glob: str) -> re.Pattern[str]:
    """`**/` = any directories (also none), `**` = anything, `*` = anything but `/`, `?` = one character but `/`."""
    out: list[str] = []
    i = 0
    while i < len(glob):
        c = glob[i]
        if glob.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif glob.startswith("**", i):
            out.append(".*")
            i += 2
        elif c == "*":
            out.append("[^/]*")
            i += 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(c))
            i += 1
    return re.compile("".join(out) + r"\Z")


def glob_match(glob: str, path: str) -> bool:
    return _compile(glob).match(path.lstrip("/")) is not None


def _any(globs: tuple[str, ...], path: str) -> bool:
    return any(glob_match(g, path) for g in globs)


def _tick(path: str) -> str:
    return f"`{path}`"


def _paths_text(paths: list[str]) -> str:
    return _tick(paths[0]) + (f" and {len(paths) - 1} more" if len(paths) > 1 else "")


def score(
    files: list[DiffFile], rules: RiskRules, migration: bool = False, head_sha: str | None = None,
    now: str | None = None,
) -> DiffRisk:
    """The level of a diff: the strictest of every rule and flag that matches, with one reason each."""
    reasons: list[DiffReason] = []
    for rule in rules.paths:
        hit = [f.path for f in files if glob_match(rule.glob, f.path)]
        if hit:
            reasons.append(DiffReason(kind="rule", level=rule.level, text=f"touches {_paths_text(hit)} (rule)"))
    lines = sum(f.added + f.deleted for f in files if not _any(GENERATED_GLOBS, f.path))
    if lines > rules.high_lines:
        reasons.append(DiffReason(kind="size", level="high",
                                  text=f"changes {lines:,} lines, more than {rules.high_lines:,} (size)"))
    elif lines > rules.medium_lines:
        reasons.append(DiffReason(kind="size", level="medium",
                                  text=f"changes {lines:,} lines, more than {rules.medium_lines:,} (size)"))
    migrations = [f.path for f in files if _any(MIGRATION_GLOBS, f.path)]
    if migrations:
        reasons.append(DiffReason(kind="flag", level="high", text=f"adds or changes a migration, {_paths_text(migrations)} (flag)"))
    elif migration:
        reasons.append(DiffReason(kind="flag", level="high", text="the Planner flagged a migration (flag)"))
    tests = [f.path for f in files if f.removed and _any(TEST_GLOBS, f.path)]
    if tests:
        reasons.append(DiffReason(kind="flag", level="medium", text=f"deletes the test file {_paths_text(tests)} (flag)"))
    reasons.sort(key=lambda r: -ORDER[r.level])  # stable: the strictest first, rule order inside a level
    return DiffRisk(
        level=max_level(*(r.level for r in reasons)), reasons=reasons, lines=lines, files=files, migration=migration,
        mode=rules.mode, head_sha=head_sha, computed_at=now or datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )


def effective(planner: Any, diff: DiffRisk | None, mode: RiskMode = "observe") -> EffectiveRisk:
    """The stricter of the Planner's level (`planner`: a `Risk` or None; None counts as high) and the diff's."""
    p_level = getattr(planner, "level", None)
    p_level = p_level if p_level in ORDER else None
    base = p_level or "high"
    d_level = diff.level if diff is not None else None
    level = max_level(base, d_level)
    said = f"The Planner said {p_level}." if p_level else "The Planner gave no level."
    top = diff.reasons[0] if diff is not None and diff.reasons and diff.level == level else None
    if top is not None:
        reason = f"{level.capitalize()}: {top.text}. {said}"
    else:
        reason = f"{level.capitalize()}: the Planner's level." if p_level else f"{level.capitalize()}: the Planner gave no level."
    return EffectiveRisk(level=level, planner_level=p_level, diff_level=d_level, reason=reason, mode=mode)


def merge_level(planner: Any, diff: DiffRisk | None, mode: RiskMode) -> RiskLevel:
    """The level the merge rules use: the Planner's, unless the repo enforces the diff risk."""
    if mode == "enforce":
        return effective(planner, diff, mode).level
    return getattr(planner, "level", None) if getattr(planner, "level", None) in ORDER else "high"  # type: ignore[return-value]


def facts_from_git(git: Any, worktree: Any, base: str, head: str = "HEAD") -> list[DiffFile] | None:
    """The changed files of `base..head`; None when the git port cannot say."""
    if git is None or not hasattr(git, "diff_stat"):
        return None
    # exact paths (no rename detection, no quoting): a file moved into a protected path must match its rule
    stat = (git.diff_numstat_exact if hasattr(git, "diff_numstat_exact") else git.diff_stat)(worktree, base, head)
    gone = set(git.deleted_between(worktree, base, head)) if hasattr(git, "deleted_between") else set()
    return [DiffFile(path=p, added=a, deleted=d, removed=p in gone) for p, a, d in stat]


def effective_risk(planner: Any, diff: DiffRisk | None) -> EffectiveRisk | None:
    """For the card and the run page: None when neither a Planner level nor a diff risk exists yet."""
    if planner is None and diff is None:
        return None
    return effective(planner, diff, diff.mode if diff is not None else "observe")


def diff_risk_from_json(text: str | None) -> DiffRisk | None:
    if not text:
        return None
    try:
        return DiffRisk.model_validate_json(text)
    except ValueError:
        return None


def row_diff_risk(row: Any) -> DiffRisk | None:
    return diff_risk_from_json(getattr(row, "risk_diff_json", None))


def risk_section(diff: DiffRisk | None, planner: Any) -> list[str]:
    """The `## Risk` part of the PR text; empty when the diff was not scored."""
    if diff is None:
        return []
    eff = effective(planner, diff, diff.mode)
    out = ["## Risk", "", eff.reason]
    if diff.mode == "observe":
        out.append("_Observe mode: the merge rules still use the Planner's level._")
    extra = [r.text for r in diff.reasons[1:4]]
    if extra:
        out += ["", *[f"- {t}" for t in extra]]
    return out + [""]
