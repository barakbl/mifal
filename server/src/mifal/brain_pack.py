"""The scoped brain pack of a prompt: a short core and 6 to 8 full notes chosen by the files the step touches
(docs/brain.md, "Scoped pack"; toggle `mifal-260-brain-pack`).

Pure: no clock, no randomness, no network. The same vault, files, texts and counters give the same pack.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from . import brain_index
from .brain import Vault, hub_for_repo, truncate_words, word_count

MAX_NOTES = 8
MIN_NOTES = 6
SECTION_CAP = 8 * 1024  # bytes, the whole brain section
CORE_MAX_WORDS = 300
_QUERY_TERMS = 40

# lower = earlier, per role and note folder
_RANK = {
    "planner": {"decisions": 0, "conventions": 1, "topics": 2, "gotchas": 3},
    "coder": {"gotchas": 0, "conventions": 2, "decisions": 3, "topics": 4},
    "reviewer": {"conventions": 0, "gotchas": 1, "decisions": 2, "topics": 4},
    "repairer": {"gotchas": 0, "conventions": 2, "decisions": 3, "topics": 4},
}
_OTHER_RANK = {"planner": 4, "coder": 1, "reviewer": 3, "repairer": 1}  # a how-to or plain note

_PATH_IN_TEXT = re.compile(r"(?<![\w/.-])((?:[\w@+.-]+/)+[\w@+.-]+\.\w+|[\w@+-]+\.(?:py|ts|tsx|js|md|yaml|yml|json|toml))\b")
_COMMAND_RE = re.compile(r"`[^`\n]*\b(?:npm|npx|uv|pytest|cargo|make|pip|yarn|pnpm|go test|python3?)\b[^`\n]*`")

_GUIDANCE = {
    "planner": "Before asking the person a question, check the decisions and conventions above, and do not ask about anything a note answers.",
    "coder": "Before running checks or changing setup, read the gotchas above that match the files or commands you are about to use.",
    "reviewer": "Check the conventions and gotchas above that match the changed files before judging.",
    "repairer": "Before diagnosing, check the notes above for the failing test or error, and cite the note if one matches.",
}


@dataclass(frozen=True)
class Pack:
    core: str = ""
    notes: list[tuple[str, str]] = field(default_factory=list)  # (note id, full body)
    #: why each note was picked: `failure` (names the failing test or error), `paths` (its `paths` match the files),
    #: `text` (full-text score only) or `filler` (filled up to the minimum with no match)
    reasons: dict[str, str] = field(default_factory=dict)

    @property
    def ids(self) -> list[str]:
        return [i for i, _ in self.notes]


def paths_in_text(text: str) -> list[str]:
    """File paths named in a text (an issue body), in order, without duplicates."""
    out: list[str] = []
    for m in _PATH_IN_TEXT.finditer(text or ""):
        p = m.group(1).removeprefix("./")
        if p not in out:
            out.append(p)
    return out


def _has_glob(s: str) -> bool:
    return any(c in s for c in "*?[")


def path_match(globs: list[str], files: list[str]) -> bool:
    """Whether a note's `paths` globs cover any of the step's files (a file entry may itself be a glob: its folder counts)."""
    from .runtime.depth import matches_paths

    if not globs:
        return False
    for f in files:
        f = f.strip().removeprefix("./")
        if not f:
            continue
        if not _has_glob(f):
            if matches_paths(f, globs):
                return True
            continue
        literal = re.split(r"[*?\[]", f, maxsplit=1)[0]
        cut = literal.rsplit("/", 1)[0] if "/" in literal else ""
        if cut and matches_paths(cut + "/x", globs):
            return True
        if any(not _has_glob(g) and (not cut or g.startswith(cut + "/")) for g in globs):
            return True
    return False


def _query(text: str) -> str:
    seen: list[str] = []
    for tok in re.findall(r"[a-z][a-z0-9_]{2,}", text.lower()):
        if tok not in brain_index._STOPWORDS and tok not in seen:
            seen.append(tok)
        if len(seen) >= _QUERY_TERMS:
            break
    return " ".join(seen)


def _folder(path: str) -> str:
    parts = path.split("/")
    if parts[0] == "topics":
        return "topics"
    return parts[3] if parts[0] == "repos" and len(parts) > 4 else ""


def failure_match(body: str, tests: list[str], errors: list[str]) -> bool:
    """Whether a note body names a failing test or an error line (the one matcher of the pack and the impact measure)."""
    return any(t in body for t in tests) or any(len(e) >= 12 and e in body for e in errors)


_failure_match = failure_match


def core_for(vault: Vault, repo: str, project_root: Path | None = None) -> str:
    """The fixed core: the hub's prose (its map of the code) without link lists and commands, and pointers to the
    repo's `docs/`; at most CORE_MAX_WORDS words. Commands come from the repo profile, never from here."""
    pointers = ""
    if project_root is not None:
        docs = sorted(p.name for p in (project_root / "docs").glob("*.md")) if (project_root / "docs").is_dir() else []
        if docs:
            pointers = "Specs and design notes are in `docs/`: " + ", ".join(f"`docs/{n}`" for n in docs[:12]) + "."
    prose: list[str] = []
    fenced = False
    for line in hub_for_repo(vault, repo).splitlines():
        s = line.strip()
        if s.startswith("```"):
            fenced = not fenced
            continue
        if fenced or "[[" in s or _COMMAND_RE.search(s):
            continue
        prose.append(line.rstrip())
    while prose and (not prose[-1].strip() or prose[-1].lstrip().startswith("#")):
        prose.pop()
    # a heading with nothing under it goes
    kept = [ln for i, ln in enumerate(prose) if not (ln.lstrip().startswith("#") and (
        i + 1 >= len(prose) or not prose[i + 1].strip() or prose[i + 1].lstrip().startswith("#")))]
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()
    room = max(CORE_MAX_WORDS - word_count(pointers), 0)
    text = truncate_words(text, room).strip() if room else ""
    return "\n\n".join(x for x in (text, pointers) if x)


def render(*, role: str, pack: Pack, vault: str, repo: str, search: bool = False) -> str:
    """The brain section of a brief for a pack: the core, the vault line, the full notes, one sentence of guidance."""
    from .runtime.roles import brain_search_prefix

    parts = ["## Brain briefing (what earlier runs learned about this repo)"]
    if pack.core:
        parts.append(pack.core)
    if vault and repo:
        text = (
            f"The brain is at `{vault}` (read-only; `Read` a path directly, as `{vault}/<path>.md`). "
            f"This repo's notes are in `repos/{repo}/`, shared ones in `topics/`."
        )
        if search:
            text += f" Search it before grep:\n`{brain_search_prefix()} \"<words>\" --repo {repo} --vault \"{vault}\"`"
        parts.append(text)
    if pack.notes:
        parts.append("The notes below were chosen for the files this step touches (`[[id]]` is the path relative to the brain folder).")
        for nid, body in pack.notes:
            parts.append(f"### [[{nid}]]\n\n{body}")
        if role in _GUIDANCE:
            parts.append(_GUIDANCE[role])
    return "\n\n".join(parts)


def select(
    vault: Vault, repo: str, role: str, files: list[str], issue_text: str, *, failure_text: str = "",
    use: dict[str, int] | None = None, project_root: Path | None = None, cap: int = SECTION_CAP,
    filler_off: frozenset[str] | set[str] = frozenset(),
) -> Pack:
    """Choose the notes for one step. Order: notes naming the failure (a failed check), notes whose `paths` match
    `files`, the role's kind of note, the full-text score (against the failing tests and errors, else the issue text),
    the use counters (`use`; reviewers pass None so one round's prompts stay identical), the id.
    Whole notes only: one that does not fit the cap is skipped. Core and framing count against `cap`.
    `Pack.reasons` says why each note went in. Notes in `filler_off` are never taken as filler (the fill-up with no
    match); they still go in when they match a failure, the files or the text score."""
    candidates = brain_index.pack_candidates(vault, repo)
    core = core_for(vault, repo, project_root)
    tests, errors = brain_index.failure_query(failure_text) if failure_text.strip() else ([], [])
    query = _query(" ".join([*tests, *errors]) if tests or errors else issue_text)
    scores: dict[str, float] = {}
    if query:
        try:
            for hit in brain_index.search(vault, query, repo, limit=500, any_terms=True):
                scores[hit.id] = hit.score
        except (sqlite3.Error, OSError):
            pass
    ranks = _RANK.get(role, _RANK["coder"])
    other = _OTHER_RANK.get(role, 1)
    use = use or {}

    def relevant(n: dict) -> tuple[bool, bool]:
        return _failure_match(n["body"], tests, errors), path_match(n["paths"], files)

    flags = {n["id"]: relevant(n) for n in candidates}
    candidates.sort(key=lambda n: (
        not flags[n["id"]][0], not flags[n["id"]][1], ranks.get(_folder(n["path"]), other),
        -scores.get(n["id"], 0.0), -use.get(n["id"], 0), n["id"],
    ))
    budget = cap - len(render(role=role, pack=Pack(core=core), vault=str(vault.path), repo=repo, search=True).encode("utf-8")) - 300
    chosen: list[tuple[str, str]] = []
    reasons: dict[str, str] = {}
    for pass_relevant in (True, False):
        for n in candidates:
            if len(chosen) >= MAX_NOTES or (not pass_relevant and len(chosen) >= MIN_NOTES):
                break
            is_rel = any(flags[n["id"]]) or n["id"] in scores
            if is_rel != pass_relevant or any(n["id"] == c for c, _ in chosen):
                continue
            if not is_rel and n["id"] in filler_off:
                continue
            size = len(f"\n\n### [[{n['id']}]]\n\n{n['body']}".encode("utf-8"))
            if size > budget:
                continue
            chosen.append((n["id"], n["body"]))
            fail, by_paths = flags[n["id"]]
            reasons[n["id"]] = "failure" if fail else "paths" if by_paths else "text" if is_rel else "filler"
            budget -= size
    return Pack(core=core, notes=chosen, reasons=reasons)
