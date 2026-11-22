"""Knowledge inbox: proposed learnings, approval, memory notes and CLAUDE.md PRs (docs/repo-knowledge.md §9).

OWNER: S3. Contract stub.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from .config import Project
from .schemas import (
    KnowledgeCounts,
    KnowledgeItem,
    KnowledgePrResult,
    KnowledgeSource,
    LearningDraft,
    UpdateKnowledgeRequest,
)

MAX_DRAFTS_PER_CALL = 10
PR_BRANCH_PREFIX = "mifal/knowledge-"


class WrongStatus(Exception):
    """409 `wrong_status`: the item is not in a state that allows the action."""


class NothingApproved(Exception):
    """409 `nothing_approved`: no approved claude_md items for a PR."""


def normalize_title(title: str) -> str:
    """Lowercase alphanumerics only (dedupe key)."""
    raise NotImplementedError


def claude_md_titles(text: str) -> list[str]:
    """Headings and `- **Title**:` bullet titles of a CLAUDE.md (dedupe)."""
    raise NotImplementedError


def apply_claude_md(current: str | None, items: list[KnowledgeItem]) -> str:
    """Pure: the new CLAUDE.md text with the items applied (§9)."""
    raise NotImplementedError


class KnowledgeStore:
    def __init__(self, project: Project, on_change: Callable[[], None] | None = None) -> None:
        self.project = project
        self.on_change = on_change or (lambda: None)

    @property
    def dir(self) -> Path:
        return self.project.mifal_dir / "knowledge" / "items"

    def list(self) -> list[KnowledgeItem]:
        """Every item, newest first."""
        raise NotImplementedError

    def get(self, item_id: str) -> KnowledgeItem:
        """KeyError when unknown."""
        raise NotImplementedError

    def counts(self) -> KnowledgeCounts:
        raise NotImplementedError

    def existing_titles(self) -> list[str]:
        """Titles of non-rejected items + CLAUDE.md (main checkout) + memory index: what agents must not repeat."""
        raise NotImplementedError

    def add_drafts(
        self, drafts: list[LearningDraft], source: KnowledgeSource | None, *, kind: str = "learning",
    ) -> list[str]:
        """Create pending items (dedupe, cap MAX_DRAFTS_PER_CALL). Returns the new ids."""
        raise NotImplementedError

    def add_claude_md_draft(self, text: str, source: KnowledgeSource | None) -> str | None:
        """One pending `claude_md_draft` item (destination claude_md); None when `text` is blank or a pending draft
        exists."""
        raise NotImplementedError

    def update(self, item_id: str, req: UpdateKnowledgeRequest) -> KnowledgeItem:
        """Edit a pending/approved item (WrongStatus otherwise; ValueError for a learning body > 8000)."""
        raise NotImplementedError

    def approve(self, item_id: str) -> KnowledgeItem:
        """memory → write the note now (applied | failed); claude_md → approved. Pending, failed: allowed."""
        raise NotImplementedError

    def reject(self, item_id: str) -> KnowledgeItem:
        raise NotImplementedError

    def open_claude_md_pr(self, git: object, github: object, base_branch: str) -> KnowledgePrResult:
        """Batch every approved claude_md item into one PR (§9). NothingApproved; GitError/GitHubError propagate
        after recording `error` on the items."""
        raise NotImplementedError
