"""Merging duplicate reviewer findings at a failed join (docs/phase2.md "The review loop").

Pure code, no agent. Findings of *different* reviewers that name the same file, lines within `LINE_WINDOW` of each
other and a similar summary become one finding: it lists every reviewer, keeps the highest severity and the text of
the finding that has it. Findings of one reviewer never merge. The join step stores the result as `findings.json`
(`save`), together with the checker's answers; `load` reads it back."""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from ..schemas import Finding
from .finding_outcomes import _norm_file, normalise
from .paths import FINDINGS_JSON

LINE_WINDOW = 3  # lines of two findings may be this far apart
SIMILARITY = 0.6  # summary similarity needed when both name a file
SIMILARITY_NO_FILE = 0.8  # ... and when they name none (no place to go by)
_SEVERITY_ORDER = {"blocking": 0, "should_fix": 1, "nice_to_have": 2}


class MergedFinding(BaseModel):
    """One finding of the join, with every verdict finding it stands for (`members[0]` is the primary)."""

    finding: Finding
    members: list[tuple[str, int]] = Field(default_factory=list)  # (step id, ordinal in that verdict)


class FindingsFile(BaseModel):
    groups: list[MergedFinding] = Field(default_factory=list)


@dataclass(frozen=True)
class Item:
    reviewer: str
    step_id: str
    ordinal: int
    finding: Finding


def _words(summary: str) -> set[str]:
    return set(re.findall(r"\w+", normalise(summary)))


def similar(a: str, b: str, threshold: float = SIMILARITY) -> bool:
    """Whether two summaries describe the same problem: the better of a character ratio and a word overlap."""
    na, nb = normalise(a), normalise(b)
    if not na or not nb:
        return False
    ratio = difflib.SequenceMatcher(None, na, nb).ratio()
    wa, wb = _words(a), _words(b)
    jaccard = len(wa & wb) / len(wa | wb) if wa | wb else 0.0
    return max(ratio, jaccard) >= threshold


def same_problem(a: Finding, b: Finding) -> bool:
    fa, fb = _norm_file(a.file), _norm_file(b.file)
    if fa != fb:
        return False
    if (a.line is None) != (b.line is None):
        return False
    if a.line is not None and b.line is not None and abs(a.line - b.line) > LINE_WINDOW:
        return False
    return similar(a.summary, b.summary, SIMILARITY if fa else SIMILARITY_NO_FILE)


def repeat_count(earlier: list[list[Finding]], current: Finding) -> int:
    """How many reviews (the earlier ones of one reviewer node, plus this one) raised `current`."""
    return 1 + sum(1 for findings in earlier if any(same_problem(f, current) for f in findings))


def repeat_counts(earlier: list[list[Finding]], current: list[Finding]) -> list[int]:
    """`repeat_count` of each current finding; `earlier` holds the findings of each earlier verdict of the node."""
    return [repeat_count(earlier, f) for f in current]


def merge(items: list[Item]) -> list[MergedFinding]:
    """The merged findings, blocking first, otherwise in the given order."""
    groups: list[list[Item]] = []
    for it in items:
        for g in groups:
            if all(m.reviewer != it.reviewer for m in g) and any(same_problem(m.finding, it.finding) for m in g):
                g.append(it)
                break
        else:
            groups.append([it])
    out: list[MergedFinding] = []
    for g in groups:
        primary = min(g, key=lambda m: _SEVERITY_ORDER[m.finding.severity])  # min keeps the first of equals
        names = list(dict.fromkeys(m.reviewer for m in g))
        finding = primary.finding.model_copy(update={"reviewer": names[0], "reviewers": names, "check": None})
        members = [(primary.step_id, primary.ordinal)] + [
            (m.step_id, m.ordinal) for m in g if m is not primary
        ]
        out.append(MergedFinding(finding=finding, members=members))
    out.sort(key=lambda m: _SEVERITY_ORDER[m.finding.severity])
    return out


def is_active(g: MergedFinding) -> bool:
    """False for a finding the checker did not confirm: it leaves the fix brief and the blocking count."""
    return g.finding.check is None or g.finding.check.status != "not_confirmed"


def save(step_dir: Path, groups: list[MergedFinding]) -> None:
    (step_dir / FINDINGS_JSON).write_text(FindingsFile(groups=groups).model_dump_json(indent=1), encoding="utf-8")


def load(step_dir: Path) -> list[MergedFinding] | None:
    """The stored groups of a join step; None when the file is missing or unreadable."""
    try:
        return FindingsFile.model_validate_json((step_dir / FINDINGS_JSON).read_text(encoding="utf-8")).groups
    except (OSError, ValueError, ValidationError):
        return None

