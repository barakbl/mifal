"""Knowledge inbox: proposed learnings, approval, memory notes and CLAUDE.md PRs (docs/repo-knowledge.md §9)."""

from __future__ import annotations

import logging
import re
import secrets
import threading
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from . import claude_memory
from .config import Project
from .runtime.ports import Git, GitError, GitHub, GitHubError
from .schemas import (
    KnowledgeCounts,
    KnowledgeItem,
    KnowledgePrResult,
    KnowledgeSource,
    LearningDraft,
    PrRef,
    UpdateKnowledgeRequest,
)
from .util import atomic_write

log = logging.getLogger("mifal.knowledge")

MAX_DRAFTS_PER_CALL = 10
PR_BRANCH_PREFIX = "mifal/knowledge-"
DEFAULT_SECTION = "Notes"
DRAFT_SECTION = "From mifal"
LEARNING_BODY_MAX = 8000
PR_COMMIT_MESSAGE = "docs: update CLAUDE.md (mifal knowledge)"
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_BULLET_TITLE_RE = re.compile(r"^\s*[-*]\s+\*\*(.+?)\*\*")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_lock = threading.RLock()


class WrongStatus(Exception):
    """409 `wrong_status`: the item is not in a state that allows the action."""


class NothingApproved(Exception):
    """409 `nothing_approved`: no approved claude_md items for a PR."""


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


def _bullet(item: KnowledgeItem) -> list[str]:
    body = item.body_md.strip().splitlines() or [""]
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


def apply_claude_md(current: str | None, items: list[KnowledgeItem]) -> str:
    """Pure: the new CLAUDE.md text with the items applied (§9)."""
    has_current = bool(current and current.strip())
    drafts = [i for i in items if i.kind == "claude_md_draft"]
    learnings = [i for i in items if i.kind != "claude_md_draft"]
    lines = (current or "").rstrip("\n").splitlines() if has_current else []
    if drafts and not has_current:
        lines = "\n\n".join(d.body_md.strip() for d in drafts).splitlines()
    else:
        for d in drafts:
            _add_to_section(lines, DRAFT_SECTION, d.body_md.strip().splitlines(), bullets=False)
    if not lines and learnings:
        lines = ["# CLAUDE.md"]
    for item in learnings:
        _add_to_section(lines, (item.section or DEFAULT_SECTION).strip() or DEFAULT_SECTION, _bullet(item), bullets=True)
    return "\n".join(lines).rstrip("\n") + "\n"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def _slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60].strip("-") or "note"


def _new_id() -> str:
    return f"k{_now().strftime('%Y%m%dT%H%M%S')}-{secrets.token_hex(2)}"


class KnowledgeStore:
    def __init__(self, project: Project, on_change: Callable[[], None] | None = None) -> None:
        self.project = project
        self.on_change = on_change or (lambda: None)

    @property
    def dir(self) -> Path:
        return self.project.mifal_dir / "knowledge" / "items"

    # ---- storage ---------------------------------------------------------------------------

    def _path(self, item_id: str) -> Path:
        if not re.fullmatch(r"k[0-9]{8}T[0-9]{6}-[0-9a-f]{4}", item_id):
            raise KeyError(item_id)
        return self.dir / f"{item_id}.json"

    def _save(self, item: KnowledgeItem) -> None:
        atomic_write(self._path(item.id), item.model_dump_json(indent=1))

    def _changed(self) -> None:
        try:
            self.on_change()
        except Exception:  # noqa: BLE001 - a bus failure never fails the write
            log.exception("knowledge change hook failed")

    def list(self) -> list[KnowledgeItem]:
        """Every item, newest first."""
        items: list[KnowledgeItem] = []
        if self.dir.is_dir():
            for path in self.dir.glob("k*.json"):
                try:
                    items.append(KnowledgeItem.model_validate_json(path.read_text(encoding="utf-8")))
                except (OSError, ValueError):
                    log.warning("skipping unreadable knowledge item %s", path.name)
        items.sort(key=lambda i: (i.created_at, i.id), reverse=True)
        return items

    def get(self, item_id: str) -> KnowledgeItem:
        """KeyError when unknown."""
        path = self._path(item_id)
        try:
            return KnowledgeItem.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise KeyError(item_id) from exc

    def counts(self) -> KnowledgeCounts:
        items = self.list()
        return KnowledgeCounts(
            pending=sum(1 for i in items if i.status == "pending"),
            approved=sum(1 for i in items if i.status == "approved" and i.destination == "claude_md"),
            applied=sum(1 for i in items if i.status == "applied"),
        )

    def _claude_md_text(self) -> str:
        try:
            return (self.project.root / "CLAUDE.md").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def existing_titles(self) -> list[str]:
        """Titles of non-rejected items + CLAUDE.md (main checkout) + memory index: what agents must not repeat."""
        titles = [i.title for i in self.list() if i.status != "rejected"]
        titles += claude_md_titles(self._claude_md_text())
        titles += claude_memory.index_titles(self.project.root)
        return list(dict.fromkeys(titles))

    # ---- creating ----------------------------------------------------------------------------

    def _known_keys(self) -> set[str]:
        keys = {normalize_title(i.title) for i in self.list() if i.status in ("pending", "approved", "applied")}
        keys |= {normalize_title(t) for t in claude_md_titles(self._claude_md_text())}
        keys |= {normalize_title(t) for t in claude_memory.index_titles(self.project.root)}
        keys.discard("")
        return keys

    def _new_item(
        self, *, kind: str, title: str, body: str, destination: str, section: str | None, memory_type: str,
        description: str, source: KnowledgeSource | None,
    ) -> KnowledgeItem:
        # agents write these (explorer, repairer, retro): never keep a secret value, CLAUDE.md items become public
        from . import profile as profile_mod

        title, body = profile_mod.redact_text(self.project, title), profile_mod.redact_text(self.project, body)
        # ids are second + 2 random bytes: many items in one second can collide, which would overwrite an item
        item_id = _new_id()
        while self._path(item_id).exists():
            item_id = _new_id()
        return KnowledgeItem(
            id=item_id, kind=kind, title=title.strip()[:120], body_md=body.strip(),  # type: ignore[arg-type]
            suggested_destination=destination, destination=destination,  # type: ignore[arg-type]
            section=section, memory_type=memory_type,  # type: ignore[arg-type]
            name=_slug(title), description=description, created_at=_iso(_now()), source=source,
        )

    def add_drafts(
        self, drafts: list[LearningDraft], source: KnowledgeSource | None, *, kind: str = "learning",
    ) -> list[str]:
        """Create pending items (dedupe, cap MAX_DRAFTS_PER_CALL). Returns the new ids."""
        with _lock:
            known = self._known_keys()
            ids: list[str] = []
            for d in drafts:
                if len(ids) >= MAX_DRAFTS_PER_CALL:
                    break
                key = normalize_title(d.title)
                if key and key in known:
                    continue
                if not d.title.strip() or not d.body_md.strip():
                    continue
                item = self._new_item(
                    kind=kind, title=d.title, body=d.body_md, destination=d.destination,
                    section=(d.section or None), memory_type=d.memory_type, description=d.description, source=source,
                )
                self._save(item)
                ids.append(item.id)
                if key:
                    known.add(key)
        if ids:
            self._changed()
        return ids

    def add_claude_md_draft(self, text: str, source: KnowledgeSource | None) -> str | None:
        """One pending `claude_md_draft` item (destination claude_md); None when `text` is blank or a pending draft
        exists."""
        if not text.strip():
            return None
        with _lock:
            if any(i.kind == "claude_md_draft" and i.status in ("pending", "approved") for i in self.list()):
                return None
            item = self._new_item(
                kind="claude_md_draft", title="CLAUDE.md draft", body=text[:24000], destination="claude_md",
                section=None, memory_type="project", description="", source=source,
            )
            self._save(item)
        self._changed()
        return item.id

    def promote_team_notes(self, notes: list[tuple[str, str]]) -> list[KnowledgeItem]:
        """Brain notes marked `team: true` (title, body) → approved CLAUDE.md items, ready for `open_claude_md_pr`.
        Titles already known (CLAUDE.md, open items) are skipped."""
        created: list[KnowledgeItem] = []
        with _lock:
            known = self._known_keys()
            for title, body in notes:
                key = normalize_title(title)
                if not title.strip() or not body.strip() or (key and key in known):
                    continue
                item = self._new_item(
                    kind="learning", title=title, body=body[:8000], destination="claude_md", section=None,
                    memory_type="project", description="", source=None,
                )
                item.status, item.decided_at = "approved", _iso(_now())
                self._save(item)
                created.append(item)
                known.add(key)
        if created:
            self._changed()
        return created

    # ---- editing -----------------------------------------------------------------------------

    def update(self, item_id: str, req: UpdateKnowledgeRequest) -> KnowledgeItem:
        """Edit a pending/approved item (WrongStatus otherwise; ValueError for a learning body > 8000)."""
        with _lock:
            item = self.get(item_id)
            if item.status not in ("pending", "approved"):
                raise WrongStatus(f"A {item.status} item cannot be edited")
            data = req.model_dump(exclude_unset=True)
            body = data.get("body_md")
            if body is not None and item.kind == "learning" and len(body) > LEARNING_BODY_MAX:
                raise ValueError(f"A learning is at most {LEARNING_BODY_MAX} characters")
            if data.get("destination") == "memory" and item.kind == "claude_md_draft":
                raise ValueError("A CLAUDE.md draft can only go to CLAUDE.md")
            if "title" in data and data["title"] is not None:
                item.title = data["title"].strip()
                item.name = _slug(item.title)
            if body is not None:
                item.body_md = body.strip()
            if data.get("destination") is not None and data["destination"] != item.destination:
                item.destination = data["destination"]
                if item.status == "approved":
                    item.status, item.decided_at = "pending", None  # decide again for the new destination
            if "section" in data:
                item.section = (data["section"] or "").strip() or None
            if data.get("memory_type") is not None:
                item.memory_type = data["memory_type"]
            item.error = None
            self._save(item)
        self._changed()
        return item

    def approve(self, item_id: str) -> KnowledgeItem:
        """memory → write the note now (applied | failed); claude_md → approved. Pending, failed: allowed."""
        with _lock:
            item = self.get(item_id)
            if item.status not in ("pending", "failed"):
                raise WrongStatus(f"A {item.status} item cannot be approved")
            now = _iso(_now())
            item.decided_at, item.error = now, None
            if item.destination == "memory":
                try:
                    item.applied_ref = claude_memory.write_note(self.project.root, item)
                    item.status, item.applied_at = "applied", now
                except OSError as exc:
                    item.status, item.error = "failed", f"Could not write the memory note: {exc}"
            else:
                item.status = "approved"
            self._save(item)
        self._changed()
        return item

    def reject(self, item_id: str) -> KnowledgeItem:
        with _lock:
            item = self.get(item_id)
            if item.status not in ("pending", "approved", "failed"):
                raise WrongStatus(f"A {item.status} item cannot be rejected")
            item.status, item.decided_at, item.error = "rejected", _iso(_now()), None
            self._save(item)
        self._changed()
        return item

    # ---- the CLAUDE.md pull request -----------------------------------------------------------

    def approved_claude_md(self) -> list[KnowledgeItem]:
        items = [i for i in self.list() if i.status == "approved" and i.destination == "claude_md"]
        return sorted(items, key=lambda i: (i.created_at, i.id))

    @staticmethod
    def _pr_body(items: list[KnowledgeItem]) -> str:
        lines = [
            "mifal proposes these additions to CLAUDE.md. Each one was learned from a run and approved in the "
            "Knowledge inbox.",
            "",
        ]
        for i in items:
            src = i.source
            if src is None:
                origin = ""
            elif src.ticket == "explore":
                origin = f" (explorer run {src.seq})"
            else:
                origin = f" (issue #{src.ticket}, run {src.seq}" + (f", step {src.node_name}" if src.node_name else "") + ")"
            what = "CLAUDE.md draft" if i.kind == "claude_md_draft" else f"{i.section or DEFAULT_SECTION}: {i.title}"
            lines.append(f"- {what}{origin}")
        lines += ["", "Review the diff, edit freely, and merge when it reads right."]
        return "\n".join(lines)

    def _record_error(self, items: list[KnowledgeItem], message: str) -> None:
        with _lock:
            for i in items:
                fresh = self.get(i.id)
                fresh.error = message
                self._save(fresh)
        self._changed()

    def open_claude_md_pr(self, git: Git, github: GitHub, base_branch: str) -> KnowledgePrResult:
        """Batch every approved claude_md item into one PR (§9). NothingApproved; GitError/GitHubError propagate
        after recording `error` on the items."""
        items = self.approved_claude_md()
        if not items:
            raise NothingApproved("No approved CLAUDE.md items")
        branch = f"{PR_BRANCH_PREFIX}{_now().strftime('%Y%m%d-%H%M%S')}"
        worktree = self.project.mifal_dir / "runtime" / "knowledge" / "worktree"
        pr = None
        try:
            git.fetch(base_branch)
            git.create_branch_worktree(worktree, branch, f"origin/{base_branch}")
            target = worktree / "CLAUDE.md"
            try:
                current: str | None = target.read_text(encoding="utf-8")
            except FileNotFoundError:
                current = None
            target.write_text(apply_claude_md(current, items), encoding="utf-8")
            if git.commit_all(worktree, PR_COMMIT_MESSAGE) is None:
                raise GitError("CLAUDE.md on the base branch already contains these changes")
            git.push(worktree, branch, False)
            pr = github.create_pr(branch, base_branch, "docs: update CLAUDE.md (mifal knowledge)", self._pr_body(items))
        except (GitError, GitHubError, OSError) as exc:
            self._record_error(items, str(exc))
            raise
        finally:
            try:
                git.remove_worktree(worktree, branch)
            except Exception:  # noqa: BLE001 - best effort; the next PR recreates the folder
                log.warning("could not remove the knowledge worktree", exc_info=True)
        assert pr is not None
        ref = PrRef(number=pr.number, url=pr.url)
        now = _iso(_now())
        with _lock:
            for i in items:
                fresh = self.get(i.id)
                fresh.status, fresh.applied_at, fresh.applied_ref, fresh.pr, fresh.error = "applied", now, pr.url, ref, None
                self._save(fresh)
        self._changed()
        return KnowledgePrResult(pr=ref, items=[i.id for i in items])


# ---- profile staleness (cached; the GET never fetches) ----------------------------------------------------

STALE_TTL_S = 15 * 60
_STALE_KEY = "profile_stale"


def base_branch_of(project: Project, github: GitHub | None, profile_base: str | None = None) -> str:
    """The branch the runtime works from: settings, else the profile's, else the GitHub default, else main."""
    from .settings import load_repo_settings

    configured = load_repo_settings(project).base_branch or profile_base
    if configured:
        return configured
    if github is not None:
        try:
            return github.repo().default_branch or "main"
        except Exception:  # noqa: BLE001 - GitHub unreachable: main is the best guess
            pass
    return "main"


def refresh_staleness(
    cache: dict[str, object], project: Project, git: Git | None, github: GitHub | None, *, force: bool = False,
) -> tuple[bool, str | None]:
    """(stale, checked_at): the profile's setup fingerprint against the one at origin/<base>, as last computed.
    Recomputed at most every STALE_TTL_S (or when the profile changed, or `force`); never fetches."""
    from . import profile as profile_mod

    try:
        prof = profile_mod.load_profile(project)
    except Exception:  # noqa: BLE001
        log.exception("could not read the repo profile")
        prof = None
    if prof is None or git is None or not prof.setup_fingerprint:  # never verified: nothing to be stale against
        return False, None
    key = (prof.verified_at, prof.setup_fingerprint, tuple(prof.setup_files))
    cached = cache.get(_STALE_KEY)
    if isinstance(cached, dict) and not force and cached["key"] == key and (
        time.monotonic() - float(cached["mono"]) < STALE_TTL_S
    ):
        return bool(cached["stale"]), str(cached["checked_at"])
    base = base_branch_of(project, github, prof.base_branch)
    try:
        current = profile_mod.setup_fingerprint(git, f"origin/{base}", profile_mod.setup_globs(prof))
    except Exception as exc:  # noqa: BLE001 - unknown ref (never fetched) or a stub: not stale, not cached
        log.info("could not compute the setup fingerprint at origin/%s: %s", base, exc)
        return False, None
    stale = current != prof.setup_fingerprint
    checked_at = _iso(_now())
    cache[_STALE_KEY] = {"key": key, "stale": stale, "checked_at": checked_at, "mono": time.monotonic()}
    return stale, checked_at


__all__ = [
    "KnowledgeStore", "NothingApproved", "WrongStatus", "apply_claude_md", "base_branch_of", "claude_md_titles",
    "normalize_title", "refresh_staleness",
]
