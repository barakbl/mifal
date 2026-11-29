"""CLAUDE.md helpers and the CLAUDE.md pull request built from brain team notes (docs/repo-knowledge.md §9)."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from . import brain, brain_index
from .brain import Vault
from .config import Project
from .runtime.ports import Git, GitError, GitHub
from .schemas import KnowledgePrResult, PrRef

log = logging.getLogger("mifal.claude_md")

PR_BRANCH_PREFIX = "mifal/knowledge-"
DEFAULT_SECTION = "Notes"
NOTE_BODY_MAX = 8000
PR_COMMIT_MESSAGE = "docs: update CLAUDE.md (mifal knowledge)"
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_BULLET_TITLE_RE = re.compile(r"^\s*[-*]\s+\*\*(.+?)\*\*")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")


class NothingToPropose(Exception):
    """409 `nothing_approved`: no team notes that CLAUDE.md does not have yet."""


@dataclass
class ClaudeMdEntry:
    title: str
    body: str
    path: str = ""


def normalize_title(title: str) -> str:
    """Lowercase alphanumerics only (dedupe key)."""
    return "".join(c for c in title.lower() if c.isalnum())


def _scan_lines(text: str) -> list[tuple[int, str, bool]]:
    """(index, line, inside_code_fence) for every line."""
    out: list[tuple[int, str, bool]] = []
    fenced = False
    for i, line in enumerate(text.splitlines()):
        if _FENCE_RE.match(line):
            out.append((i, line, True))
            fenced = not fenced
            continue
        out.append((i, line, fenced))
    return out


def claude_md_titles(text: str) -> list[str]:
    """Headings and `- **Title**:` bullet titles of a CLAUDE.md (dedupe)."""
    titles: list[str] = []
    for _, line, fenced in _scan_lines(text):
        if fenced:
            continue
        if (m := _HEADING_RE.match(line)) is not None:
            titles.append(m.group(2))
        elif (b := _BULLET_TITLE_RE.match(line)) is not None:
            titles.append(b.group(1).rstrip(":").strip())
    return titles


def _bullet(item: ClaudeMdEntry) -> list[str]:
    body = item.body.strip().splitlines() or [""]
    first = f"- **{' '.join(item.title.split())}**: {body[0].strip()}".rstrip()
    return [first, *[("  " + ln.rstrip() if ln.strip() else "") for ln in body[1:]]]


def _find_section(lines: list[str], section: str) -> tuple[int, int] | None:
    """(heading index, end index) of the `## <section>` block (ends at the next heading of level ≤ 2)."""
    want = section.strip().lower()
    start: int | None = None
    fenced = False
    for i, line in enumerate(lines):
        if _FENCE_RE.match(line):
            fenced = not fenced
            continue
        if fenced:
            continue
        m = _HEADING_RE.match(line)
        if m is None:
            continue
        if start is None:
            if len(m.group(1)) == 2 and m.group(2).strip().lower() == want:
                start = i
        elif len(m.group(1)) <= 2:
            return start, i
    return (start, len(lines)) if start is not None else None


def _add_to_section(lines: list[str], section: str, block: list[str], *, bullets: bool) -> None:
    found = _find_section(lines, section)
    if found is None:
        while lines and not lines[-1].strip():
            lines.pop()
        if lines:
            lines.append("")
        lines.extend([f"## {section}", "", *block])
        return
    _, end = found
    last = end
    while last > 0 and not lines[last - 1].strip():
        last -= 1
    is_list = last > 0 and bool(re.match(r"^\s*[-*]\s", lines[last - 1]) or lines[last - 1].startswith("  "))
    insert = list(block)
    if last > 0 and lines[last - 1].startswith("##") and bullets:
        insert = ["", *insert]  # directly under the heading
    elif not (bullets and is_list):
        insert = ["", *insert]
    if end < len(lines):
        insert = [*insert, ""]
    lines[last:end] = insert




def apply_claude_md(current: str | None, entries: list[ClaudeMdEntry]) -> str:
    """Pure: the new CLAUDE.md text with the entries added as bullets under `## Notes` (§9)."""
    has_current = bool(current and current.strip())
    lines = (current or "").rstrip("\n").splitlines() if has_current else []
    if not lines and entries:
        lines = ["# CLAUDE.md"]
    for entry in entries:
        _add_to_section(lines, DEFAULT_SECTION, _bullet(entry), bullets=True)
    return "\n".join(lines).rstrip("\n") + "\n"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def read_claude_md(root: Path) -> str:
    """CLAUDE.md of the main checkout ("" when missing or unreadable)."""
    try:
        return (root / "CLAUDE.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def team_entries(vault: Vault, repo: str, claude_md_text: str) -> list[ClaudeMdEntry]:
    """Merged brain notes of `repo` marked `team: true` that CLAUDE.md does not have yet (by normalized title)."""
    known = {normalize_title(t) for t in claude_md_titles(claude_md_text)}
    known.discard("")
    out: list[ClaudeMdEntry] = []
    for n in sorted(brain_index.list_notes(vault, repo), key=lambda n: n.path):
        if not n.team or not n.title.strip():
            continue
        key = normalize_title(n.title)
        if key and key in known:
            continue
        body = brain.split_frontmatter(vault.read_note(n.path))[1].strip()
        if (m := re.match(r"#\s+[^\n]*\n", body + "\n")) is not None:  # notes start with their own `# Title`
            body = body[m.end():].strip()
        if not body:
            continue
        out.append(ClaudeMdEntry(title=n.title.strip(), body=body[:NOTE_BODY_MAX], path=n.path))
        if key:
            known.add(key)
    return out


def _pr_body(entries: list[ClaudeMdEntry]) -> str:
    lines = [
        "mifal proposes these additions to CLAUDE.md. Each one was learned from runs and kept as a team note in the "
        "brain.",
        "",
    ]
    lines += [f"- {DEFAULT_SECTION}: {e.title}" for e in entries]
    lines += ["", "Review the diff, edit freely, and merge when it reads right."]
    return "\n".join(lines)


def open_claude_md_pr(
    project: Project, git: Git, github: GitHub, base_branch: str, entries: list[ClaudeMdEntry],
) -> KnowledgePrResult:
    """One PR with every entry added to CLAUDE.md (§9). NothingToPropose; GitError/GitHubError propagate."""
    if not entries:
        raise NothingToPropose("No team notes that CLAUDE.md does not have yet")
    branch = f"{PR_BRANCH_PREFIX}{_now().strftime('%Y%m%d-%H%M%S')}"
    worktree = project.mifal_dir / "runtime" / "knowledge" / "worktree"
    pr = None
    try:
        git.fetch(base_branch)
        git.create_branch_worktree(worktree, branch, f"origin/{base_branch}")
        target = worktree / "CLAUDE.md"
        try:
            current: str | None = target.read_text(encoding="utf-8")
        except FileNotFoundError:
            current = None
        target.write_text(apply_claude_md(current, entries), encoding="utf-8")
        if git.commit_all(worktree, PR_COMMIT_MESSAGE) is None:
            raise GitError("CLAUDE.md on the base branch already contains these changes")
        git.push(worktree, branch, False)
        pr = github.create_pr(branch, base_branch, "docs: update CLAUDE.md (mifal knowledge)", _pr_body(entries))
    finally:
        try:
            git.remove_worktree(worktree, branch)
        except Exception:  # noqa: BLE001 - best effort; the next PR recreates the folder
            log.warning("could not remove the knowledge worktree", exc_info=True)
    assert pr is not None
    return KnowledgePrResult(pr=PrRef(number=pr.number, url=pr.url), items=[e.title for e in entries])


__all__ = [
    "ClaudeMdEntry", "NothingToPropose", "apply_claude_md", "claude_md_titles", "normalize_title",
    "open_claude_md_pr", "read_claude_md", "team_entries",
]
