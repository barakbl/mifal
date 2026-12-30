"""Changes to the GitHub issue while a run is going (docs/phase2.md, "Issue changes during a run").

Pure helpers: what counts as a change (the body, the comments people wrote; never mifal's own comments, labels or
`updated_at`), the acceptance criteria of a body, and the markdown that tells an agent what changed."""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

from .ports import GhComment, GhIssueDetail
from .status_comment import is_mifal_comment

#: the body diff and each new comment are cut to this size in the brief
_DIFF_CAP = 6 * 1024
_COMMENT_CAP = 1536
_MAX_NEW_COMMENTS = 10

_HEADING = re.compile(r"^\s{0,3}#{1,6}\s*(.*?)\s*#*\s*$")
#: the heading of the acceptance criteria, as a regex: "Acceptance criteria" or "Done when", any case, with or without a colon.
#: One rule for `criteria_of` and for the sections `cap_ticket` keeps (#1580)
CRITERIA_HEADING = r"(?:acceptance criteria|done when)\s*:?"
_CRITERIA = re.compile(CRITERIA_HEADING, re.I)
_CHECKBOX = re.compile(r"^([-*+]\s+)\[[ xX]\]\s*")


@dataclass
class IssueChange:
    body_diff: str = ""
    comments: list[GhComment] = field(default_factory=list)


def criteria_of(body: str) -> str | None:
    """The `Acceptance criteria` (or `Done when`) section of an issue body, normalised: checkbox state, blank lines and runs of
    spaces are dropped, so ticking a box is no change. None = the body has no such heading."""
    lines: list[str] = []
    inside = found = False
    for raw in body.splitlines():
        m = _HEADING.match(raw)
        if m is not None:
            inside = _CRITERIA.fullmatch(m.group(1).strip()) is not None
            found = found or inside
            continue
        if not inside:
            continue
        line = _CHECKBOX.sub(r"\1", raw.strip())
        line = " ".join(line.split())
        if line:
            lines.append(line)
    return "\n".join(lines) if found else None


def _cap(text: str, limit: int) -> str:
    data = text.strip()
    raw = data.encode("utf-8")
    if len(raw) <= limit:
        return data
    return raw[:limit].decode("utf-8", errors="ignore") + "\n… (truncated)"


def body_diff(old: str, new: str) -> str:
    """A unified diff of two issue bodies ("" = the same)."""
    if old == new:
        return ""
    lines = difflib.unified_diff(
        old.splitlines(), new.splitlines(), fromfile="issue (before)", tofile="issue (now)", lineterm="", n=2
    )
    return "\n".join(lines)


def diff_issue(old: GhIssueDetail, new: GhIssueDetail) -> IssueChange | None:
    """What a person changed between two snapshots: the body, and comments that are new or were edited. mifal's
    own comments (`<!-- mifal:` markers), labels, the title and `updated_at` never count. None = no change."""
    known = {c.id: c.body for c in old.comments}
    fresh = [c for c in new.comments if not is_mifal_comment(c.body) and known.get(c.id) != c.body]
    diff = body_diff(old.body, new.body)
    if not diff and not fresh:
        return None
    return IssueChange(body_diff=diff, comments=fresh)


def render_change_md(change: IssueChange) -> str:
    """The body diff and the new comments, as markdown (the brief adds the heading)."""
    parts: list[str] = []
    if change.body_diff:
        parts += ["### The description changed", "", "```diff", _cap(change.body_diff, _DIFF_CAP), "```"]
    shown = change.comments[-_MAX_NEW_COMMENTS:]
    if shown:
        parts += ["", f"### New comments ({len(shown)})"] if parts else [f"### New comments ({len(shown)})"]
        for c in shown:
            parts += ["", f"**{c.author or 'unknown'}** ({c.created_at}):", _cap(c.body, _COMMENT_CAP)]
    return "\n".join(parts).strip()


def overlap_choice_read(answer: str, note: str = "") -> tuple[str, bool]:
    """Map a reply to the "overlap" review to `drop`, `wait` or `go`: the first choice word in the answer (or the
    note) decides; anything else means `go` (the person was asked and did not hold the run back). The flag is True
    when no choice word was found, so the choice is inferred."""
    text = (answer.strip() or note.strip()).lower()
    for word in re.findall(r"[a-z]+", text):
        if word in ("drop", "dropped", "narrow"):
            return "drop", False
        if word in ("wait", "waiting", "park", "block"):
            return "wait", False
        if word in ("go", "ahead", "continue", "proceed"):
            return "go", False
    return "go", True


def overlap_choice(answer: str, note: str = "") -> str:
    return overlap_choice_read(answer, note)[0]


def ticket_changed_choice_read(answer: str, note: str = "") -> tuple[str, bool]:
    """Map a reply to the "ticket changed" review to `replan`, `continue` or `ignore`: the first choice word in the
    answer (or the note) decides; anything else means `continue`, the safe choice: the reviewers see the new text.
    The flag is True when no choice word was found, so the choice is inferred."""
    text = (answer.strip() or note.strip()).lower().replace("re-plan", "replan").replace("re plan", "replan")
    for word in re.findall(r"[a-z]+", text):
        if word in ("replan", "replanning"):
            return "replan", False
        if word in ("ignore", "ignored", "skip"):
            return "ignore", False
        if word == "continue":
            return "continue", False
    return "continue", True


def ticket_changed_choice(answer: str, note: str = "") -> str:
    return ticket_changed_choice_read(answer, note)[0]


def with_read_as(note: str, choice: str, inferred: bool) -> str:
    """The note with "Read as: <choice>" added when the choice was inferred from free text."""
    if not inferred:
        return note
    line = f"Read as: {choice}"
    return f"{note}\n\n{line}" if note else line
