"""Re-checking brain notes against the code (docs/brain.md §13).

A merged PR queues every note of its repo whose `paths` or cited evidence files it touched; a note whose stated
command differs from the repo profile's, and a note that cites nothing, are queued too. The librarian's "recheck" mode
(runtime/librarian.py) answers each queued note: confirmed, rewrite, retire or unsure (it could not check: the note stays). A retired note moves to
`repos/<owner>/<name>/retired/`: out of the index and the prompts, still in git. `Restore` moves it back.

This module holds the code side: matching, the queue (table `brain_recheck`), the command check, retire by use, retire
and restore. It never runs an agent.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, select

from . import brain, brain_gen, brain_index, brain_judged, brain_pack
from .brain import RETIRED_DIR, BrainError, Vault, make_note, split_frontmatter
from .db import BrainRecheck, utcnow
from .runtime import brain_usage
from .schemas import BrainRetiredNote, RepoProfile
from .vcs import git_safe

log = logging.getLogger("mifal.brain_recheck")

UNUSED_DAYS = 30  # a `test-howto` note nobody was shown or opened it in this long is proposed for retirement
ANSWERS = ("confirmed", "rewrite", "retire", "unsure")
UNSURE_DAYS = 30  # a note the pass could not check is asked again after this long at the earliest (or when its code changes)
REASON_BLIND = "blind-retired"  # the second look at a note that got `retire` for `no-evidence` when the pass could not read the repo
REASON_RESTORE = "restore-check"  # a note retired blind: if it is right after all, the pass proposes to restore it
#: notes retired in early December 2026 for "I couldn't reach the repo's code", queued once for a look (repo -> note stems)
BLIND_RETIRED = {
    "barakbl/mifal": (
        "hub-loop-test-fake-runtime-has-no-engine",
        "settings-sections-use-base-ui-select-not-native-select",
    ),
}
RETIRABLE_BY_USE = "test-howto"  # a `decision` (or any other kind) is never retired for lack of use
_NOT_NOTES = ("_hub.md", "how-to-run.md")


# ---- the notes of a repo -----------------------------------------------------------------------------------


def repo_notes(vault: Vault, repo: str, hubs: bool = False) -> list[tuple[str, dict, str]]:
    """(note id, frontmatter, body) of every merged note of `repo` (retired ones are not in `note_files`)."""
    out: list[tuple[str, dict, str]] = []
    prefix = f"repos/{repo}/"
    for p in brain_index.note_files(vault):
        rel = p.relative_to(vault.path).as_posix()
        if not rel.startswith(prefix) or (not hubs and rel.rsplit("/", 1)[-1] in _NOT_NOTES):
            continue
        meta, body = split_frontmatter(p.read_text(encoding="utf-8", errors="replace"))
        out.append((rel[:-3], meta, body))
    return out


def changed_files(repo_root: Path, base: str, head: str) -> list[str]:
    """The files that differ between two commits of the repo (real git); [] when git cannot tell."""
    try:
        proc = git_safe.run(
            ["git", "-c", "core.quotepath=false", "diff", "--name-only", f"{base}..{head}"],
            cwd=repo_root, capture_output=True, text=True, timeout=60, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.info("recheck: git diff failed: %s", exc)
        return []
    return [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()] if proc.returncode == 0 else []


def _evidence_files(meta: dict, body: str) -> list[str]:
    return [path for _item, path, _sym in brain_index._code_items(brain_index.evidence_of(meta, body))]  # noqa: SLF001


def matching_notes(vault: Vault, repo: str, files: list[str]) -> list[tuple[str, str]]:
    """[(note id, reason)] of the notes the changed `files` touch: reason "paths" (a file under the note's `paths`) or
    "evidence" (a file the note cites). Each note once."""
    changed = {f.strip().removeprefix("./") for f in files if f.strip()}
    out: list[tuple[str, str]] = []
    for nid, meta, body in repo_notes(vault, repo):
        if brain_pack.path_match(brain_index.paths_of(meta), sorted(changed)):
            out.append((nid, "paths"))
        elif changed & set(_evidence_files(meta, body)):
            out.append((nid, "evidence"))
    return out


# ---- the command check -------------------------------------------------------------------------------------

_SPAN_RE = re.compile(r"`([^`\n]+)`")
_KINDS = (  # first match wins
    ("typecheck", re.compile(r"\btsc\b|npm run typecheck|\bmypy\b|\bpyright\b")),
    ("lint", re.compile(r"npm run lint|\bruff\b|\boxlint\b|\beslint\b")),
    ("build", re.compile(r"npm run build")),
    ("install", re.compile(r"\buv sync\b|\bnpm ci\b|\bnpm install\b|\bpip install\b")),
    ("test", re.compile(r"\bpytest\b|\bnpm (run )?test\b|\bvitest\b")),
)
_FP_PREFIX = "fp:"
_SPLIT_RE = re.compile(r"&&|\|\||;")
_PATHISH_RE = re.compile(r"::|\.(py|tsx?|md)\b|\btests?/|\bsrc/|\be2e/")


def _norm(cmd: str) -> str:
    """A command with the noise that does not change what it runs removed: parentheses, `env -u X`, `VAR=value`."""
    cmd = re.sub(r"\benv\s+-u\s+\S+", " ", cmd)
    cmd = re.sub(r"(?<![\w-])[A-Z_][A-Z0-9_]*=\S+", " ", cmd)
    cmd = cmd.replace("(", " ").replace(")", " ")
    return " ".join(cmd.split())


def command_kind(cmd: str) -> str | None:
    for kind, rx in _KINDS:
        if rx.search(cmd):
            return kind
    return None


def stated_commands(text: str) -> list[tuple[str, str]]:
    """[(kind, command)] of the install, test, lint, typecheck and build commands a note states in backticks. A command
    that names one file or test (a narrowed run) is not a statement about the repo's command."""
    out: list[tuple[str, str]] = []
    for m in _SPAN_RE.finditer(text):
        # `cd web && npm ci && npm run lint` states three commands: each part is classified and compared alone
        for part in _SPLIT_RE.split(m.group(1).split(" -- ", 1)[0]):
            cmd = _norm(part)
            kind = command_kind(cmd)
            if kind and not _PATHISH_RE.search(cmd):
                out.append((kind, cmd))
    return out


def profile_command(profile: RepoProfile, kind: str) -> str | None:
    cmd = profile.install if kind == "install" else profile.commands.get(kind)  # type: ignore[call-overload]
    return _norm(cmd.command) if cmd is not None and cmd.command.strip() else None


def command_mismatch(text: str, profile: RepoProfile | None) -> list[str]:
    """The commands in `text` that differ from the profile's command of their kind (empty without a profile or when the
    profile has no command of that kind). A command that is part of the profile's one is the same command."""
    if profile is None:
        return []
    out: list[str] = []
    for kind, cmd in stated_commands(text):
        theirs = profile_command(profile, kind)
        if theirs is not None and cmd not in theirs:
            out.append(cmd)
    return out


def command_fingerprint(text: str, profile: RepoProfile | None) -> str | None:
    """A hash of the mismatching commands of `text` and the profile's commands they differ from; None when none differ.
    The same note and profile give the same fingerprint, so a confirmed answer stays valid until one of them changes."""
    if profile is None:
        return None
    bad = {c for c in command_mismatch(text, profile)}
    if not bad:
        return None
    parts = sorted((k, c, profile_command(profile, k) or "") for k, c in stated_commands(text) if c in bad)
    return hashlib.sha1(json.dumps(parts).encode()).hexdigest()[:16]


# ---- the queue ---------------------------------------------------------------------------------------------


@dataclass
class Due:
    note_id: str
    reasons: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    prs: list[int] = field(default_factory=list)
    evidence: dict[str, str] = field(default_factory=dict)  # reason -> JSON of what a measured trigger found


def _aware(dt: datetime | None) -> datetime | None:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _open_row(s: Session, note_id: str) -> BrainRecheck | None:
    return s.exec(select(BrainRecheck).where(BrainRecheck.note_id == note_id, BrainRecheck.done_at == None)).first()  # noqa: E711


def _queue(
    s: Session, note_id: str, reason: str, pr: int | None, files: list[str], now: datetime | None = None,
) -> bool:
    """Queue a note, or add `files` to its open row. True when a new row was made."""
    row = _open_row(s, note_id)
    if row is not None:
        merged = list(dict.fromkeys([*json.loads(row.files or "[]"), *files]))[:200]
        row.files = json.dumps(merged)
        row.pr = pr if pr is not None else row.pr
        s.add(row)
        return False
    s.add(BrainRecheck(
        note_id=note_id, reason=reason, pr=pr, files=json.dumps(files[:200]), queued_at=now or utcnow(),
    ))
    return True


def enqueue_merge(
    engine: Engine, vault: Vault, repo: str, pr: int | None, files: list[str], profile: RepoProfile | None = None,
    now: datetime | None = None,
) -> list[str]:
    """A PR merged into the base branch: queue the notes its `files` touch (once each), and the notes whose command
    differs from the `profile`'s. Returns the ids newly queued. An unrelated merge queues nothing."""
    found = matching_notes(vault, repo, files) if files else []
    queued: list[str] = []
    with Session(engine) as s:
        for nid, reason in found:
            if _queue(s, nid, reason, pr, files, now):
                queued.append(nid)
        s.commit()
    return queued + queue_commands(engine, vault, repo, profile, now)


def queue_commands(
    engine: Engine, vault: Vault, repo: str, profile: RepoProfile | None, now: datetime | None = None,
) -> list[str]:
    """Queue each note (the hub too) whose stated command differs from the profile's. A note is queued for a wrong
    command once a week at most: an answer of "confirmed" must not bring it back at every merge."""
    if profile is None:
        return []
    horizon = (now or utcnow()) - timedelta(days=7)
    queued: list[str] = []
    with Session(engine) as s:
        for nid, meta, body in repo_notes(vault, repo, hubs=True):
            text = body.split(brain.GENERATED_MARKER, 1)[0]
            fp = command_fingerprint(text, profile)
            if fp is None:
                continue
            rows = s.exec(select(BrainRecheck).where(BrainRecheck.note_id == nid, BrainRecheck.reason == "command")).all()
            if any(r.answer == "confirmed" and f"{_FP_PREFIX}{fp}" in json.loads(r.files or "[]") for r in rows):
                continue  # confirmed for this very wording and profile: asking again would give the same answer
            recent = [
                r for r in rows
                if r.done_at is not None and (_aware(r.done_at) or horizon) > horizon
            ]
            if recent:
                continue
            if _queue(s, nid, "command", None, [], now):
                queued.append(nid)
        s.commit()
    return queued


def queue_no_evidence(engine: Engine, vault: Vault, repo: str, now: datetime | None = None) -> list[str]:
    """Queue each note that cites nothing, once: a note that was ever queued for it (open or answered) is not queued
    again. The pass adds a `path:line` or proposes retirement. Exception: a note the pass answered `unsure` is asked
    again `UNSURE_DAYS` days after that answer."""
    now = now or utcnow()
    horizon = now - timedelta(days=UNSURE_DAYS)
    queued: list[str] = []
    with Session(engine) as s:
        seen: set[str] = set()
        for r in s.exec(select(BrainRecheck).where(BrainRecheck.reason.in_(("no-evidence", REASON_BLIND)))).all():  # type: ignore[attr-defined]
            if r.answer == "unsure" and r.done_at is not None and (_aware(r.done_at) or now) <= horizon:
                continue  # unsure long enough ago: it may be asked again
            seen.add(r.note_id)
        for nid, meta, body in repo_notes(vault, repo):
            if nid in seen or brain_index.evidence_of(meta, body):
                continue
            if _queue(s, nid, "no-evidence", None, [], now):
                queued.append(nid)
        s.commit()
    return queued


def requeue_blind(engine: Engine, vault: Vault, repo: str, now: datetime | None = None) -> list[str]:
    """The second look (once per note, so calling it again changes nothing). Before the pass could read the repo it
    answered `retire` for `no-evidence` without having seen any code. Queue again, with the reason `blind-retired`,
    each note of `repo` that got such an answer and is still in the brain (the retirement was refused or never merged),
    and queue the notes of `BLIND_RETIRED` that sit in `retired/` with the reason `restore-check`. Returns the ids."""
    pending_gone: set[str] = set()
    if vault.has_pending():
        try:
            pending_gone = {n.id for n in vault.pending(repo).notes if n.change == "deleted"}
        except BrainError as exc:
            log.info("recheck: could not read the pending notes: %s", exc)
    queued: list[str] = []
    with Session(engine) as s:
        rows = s.exec(select(BrainRecheck)).all()
        looked = {r.note_id for r in rows if r.reason in (REASON_BLIND, REASON_RESTORE)}
        blind = {r.note_id for r in rows if r.reason == "no-evidence" and r.answer == "retire"}
        for nid, _meta, _body in repo_notes(vault, repo):
            if nid in blind and nid not in looked and nid not in pending_gone and _queue(s, nid, REASON_BLIND, None, [], now):
                queued.append(nid)
        for stem in BLIND_RETIRED.get(repo, ()):
            nid = f"repos/{repo}/{RETIRED_DIR}/{stem}"
            if nid not in looked and (vault.path / f"{nid}.md").is_file() and _queue(s, nid, REASON_RESTORE, None, [], now):
                queued.append(nid)
        s.commit()
    return queued


def enqueue_manual(engine: Engine, note_id: str) -> bool:
    """"Re-check now" in the map panel: queue the note with the reason `manual`. False when it already waits."""
    with Session(engine) as s:
        made = _queue(s, note_id, "manual", None, [])
        s.commit()
    return made


def queue_position(engine: Engine, note_id: str) -> int:
    """1-based place of the note in the queue (0 when it is not queued)."""
    ids = [d.note_id for d in due(engine, limit=10_000)]
    return ids.index(note_id) + 1 if note_id in ids else 0


def open_note_ids(engine: Engine) -> set[str]:
    with Session(engine) as s:
        return {r.note_id for r in s.exec(select(BrainRecheck).where(BrainRecheck.done_at == None)).all()}  # noqa: E711


def due(engine: Engine, limit: int = 10) -> list[Due]:
    """The queued notes, oldest first, one entry per note with every reason and file collected (at most `limit`)."""
    with Session(engine) as s:
        rows = s.exec(select(BrainRecheck).where(BrainRecheck.done_at == None).order_by(BrainRecheck.queued_at, BrainRecheck.id)).all()  # noqa: E711
    out: dict[str, Due] = {}
    for r in rows:
        d = out.get(r.note_id)
        if d is None:
            if len(out) >= limit:
                continue
            d = out[r.note_id] = Due(r.note_id)
        if r.reason not in d.reasons:
            d.reasons.append(r.reason)
        d.files += [f for f in json.loads(r.files or "[]") if f not in d.files]
        if r.evidence:
            d.evidence[r.reason] = r.evidence
        if r.pr is not None and r.pr not in d.prs:
            d.prs.append(r.pr)
    return list(out.values())


def mark_done(
    engine: Engine, note_id: str, answer: str, now: datetime | None = None, fingerprint: str | None = None,
) -> None:
    """Close the open rows with `answer`. With a `fingerprint` (command_fingerprint) the closed command rows remember it."""
    with Session(engine) as s:
        for r in s.exec(select(BrainRecheck).where(BrainRecheck.note_id == note_id, BrainRecheck.done_at == None)).all():  # noqa: E711
            r.done_at, r.answer = now or utcnow(), answer
            if fingerprint and r.reason == "command":
                r.files = json.dumps([f"{_FP_PREFIX}{fingerprint}"])
            s.add(r)
        s.commit()


def on_merged(project: Any, engine: Engine, gh: Any, pr: Any, now: datetime | None = None) -> list[str]:
    """Best effort, never raises: a PR merged into the base branch. Queues the notes it touches. The pass itself runs
    later (`Runtime.maybe_brain`), at most once an hour."""
    try:
        from . import profile as repo_profile
        from .settings import load_settings

        settings = load_settings(project)
        repo = settings.repo or gh.repo().full_name
        vault = Vault(brain.brain_dir(settings.brain_dir))
        if not repo or not (vault.path / ".git").exists():
            return []
        try:
            files = gh.list_pr_files(pr.number)
        except Exception as exc:  # noqa: BLE001 - fall back to git when GitHub does not say
            log.info("recheck: no file list for PR #%s from GitHub: %s", pr.number, exc)
            files = changed_files(project.root, f"{pr.merge_commit_sha}^", pr.merge_commit_sha) if pr.merge_commit_sha else []
        return enqueue_merge(engine, vault, repo, pr.number, list(files), repo_profile.load_profile(project), now)
    except Exception as exc:  # noqa: BLE001 - a merge never fails for this
        log.warning("recheck: could not queue the notes of PR #%s: %s", getattr(pr, "number", "?"), exc)
        return []


# ---- the diff the pass reads ---------------------------------------------------------------------------------

DIFF_CAP = 6000


def fetch_base(repo_root: Path) -> bool:
    """Best effort: bring the base branch up to date, so the diff includes the PR that was just merged on GitHub.
    False when there is no remote or the fetch fails (the checkout is then used as it is)."""
    try:
        r = git_safe.run(["git", "fetch", "--quiet", "origin"], cwd=repo_root, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        log.info("recheck: git fetch failed: %s", exc)
        return False
    return r.returncode == 0


def base_sha(repo_root: Path) -> str | None:
    """The commit the base branch points at (the tree `brain_index.note_evidence_ok` checks); None when the checkout has
    no base branch or is no git repo."""
    base = brain_index.main_branch(repo_root)
    if base is None:
        return None
    try:
        proc = git_safe.run(["git", "rev-parse", base], cwd=repo_root, capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        log.info("recheck: git rev-parse failed: %s", exc)
        return None
    sha = proc.stdout.strip()
    return sha if proc.returncode == 0 and sha else None


def code_tree(repo_root: Path, sha: str, dest: Path) -> Path:
    """A detached `git worktree` of `sha` at `dest`: what the pass reads (the live checkout may be on another branch or
    dirty). Raises BrainError when git cannot make it."""
    if dest.exists():
        drop_code_tree(repo_root, dest)
    try:
        proc = git_safe.add_worktree(
            lambda cwd, *a: git_safe.run(["git", *a], cwd=cwd, capture_output=True, text=True, timeout=120, check=False),
            repo_root, dest, sha, ["--detach"],
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise BrainError(f"cannot check out the base branch: {exc}") from exc
    if proc.returncode != 0:
        raise BrainError(f"cannot check out the base branch: {proc.stderr.strip()[:200]}")
    return dest


def drop_code_tree(repo_root: Path, dest: Path) -> None:
    """Remove the worktree made by `code_tree`; never raises."""
    try:
        proc = git_safe.run(
            ["git", "worktree", "remove", "--force", str(dest)], cwd=repo_root, capture_output=True, text=True, timeout=120, check=False,
        )
        if proc.returncode == 0:
            return
    except (OSError, subprocess.SubprocessError) as exc:
        log.info("recheck: git worktree remove failed: %s", exc)
    shutil.rmtree(dest, ignore_errors=True)
    git_safe.run(["git", "worktree", "prune"], cwd=repo_root, capture_output=True, check=False)


def code_diff(repo_root: Path, files: list[str], limit: int = 4) -> tuple[str, str]:
    """(diff, head sha): the last `limit` commits to the base branch that touched `files`, capped; the sha is the base
    branch's tip, what a confirmation is recorded against. ("", "") when git has no answer."""
    base = brain_index.main_branch(repo_root)
    if base is None:
        return "", ""
    try:
        sha = git_safe.run(["git", "rev-parse", base], cwd=repo_root, capture_output=True, text=True, timeout=30).stdout.strip()
        diff = ""
        if files:
            diff = git_safe.run(
                ["git", "log", f"--max-count={limit}", "-p", "--format=commit %h %s", base, "--", *files[:30]],
                cwd=repo_root, capture_output=True, text=True, timeout=60,
            ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        log.info("recheck: git log failed: %s", exc)
        return "", ""
    return diff[:DIFF_CAP], sha[:12]


# ---- confirm, retire, restore ------------------------------------------------------------------------------


def _rewrite_meta(path: Path, updates: dict[str, Any], drop: tuple[str, ...] = ()) -> None:
    meta, body = split_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
    meta = {k: v for k, v in meta.items() if k not in drop}
    meta.update(updates)
    path.write_text(make_note(meta, body), encoding="utf-8")


def mark_confirmed(vault: Vault, wt: Path | None, rel: str, sha: str, today: str) -> bool:
    """The re-check found the note right: `last_confirmed` (the day) and `confirmed_commit`. A note with a change
    waiting in the pending worktree `wt` is updated there (no merge conflict later); any other goes straight to the
    merged vault, like a `verified` bump: it changes no word of the note. False when the note is gone."""
    if wt is not None and vault.git("diff", "--name-only", f"{brain.MAIN}...{brain.PENDING}", "--", rel, check=False).strip():
        if not (wt / rel).is_file():
            return False
        _rewrite_meta(wt / rel, {"last_confirmed": today, "confirmed_commit": sha})
        return True
    src = vault.path / rel
    if not src.is_file():
        return False
    meta, body = split_frontmatter(src.read_text(encoding="utf-8", errors="replace"))
    meta.update({"last_confirmed": today, "confirmed_commit": sha})
    return vault.write_main(rel, make_note(meta, body), f"Re-checked {rel}: still right")


def retire_note(
    vault: Vault, wt: Path, rel: str, reason: str, today: str, by: str = "recheck",
) -> str:
    """Move `rel` to the repo's `retired/` folder in the pending worktree `wt` (a `git mv`, so the history follows).
    The frontmatter keeps where it came from (`retired_from`). Returns the new path."""
    repo = brain._repo_of_path(rel)  # noqa: SLF001
    if repo is None or not rel.endswith(".md") or not (wt / rel).is_file():
        raise BrainError(f"cannot retire {rel}: not a note of a repo")
    stem, n = Path(rel).stem, 1
    dst = f"repos/{repo}/{RETIRED_DIR}/{stem}.md"
    while (wt / dst).exists():
        n += 1
        dst = f"repos/{repo}/{RETIRED_DIR}/{stem}-{n}.md"
    (wt / dst).parent.mkdir(parents=True, exist_ok=True)
    vault.git("mv", rel, dst, cwd=wt)
    _rewrite_meta(wt / dst, {"retired": today, "retired_from": rel, "retired_reason": reason[:300], "retired_by": by})
    return dst


def restore_pending(vault: Vault, wt: Path, rel: str, today: str) -> str | None:
    """Move the retired note `rel` back to where it came from, in the pending worktree `wt` (a `git mv`; the owner
    approves it in the pending diff). None when `rel` is not there or its old path is taken. Returns the new path."""
    src = wt / rel
    if not brain.is_retired(rel) or not src.is_file():
        return None
    meta, _ = split_frontmatter(src.read_text(encoding="utf-8", errors="replace"))
    dst = _restore_target(rel, meta)
    if (wt / dst).exists():
        return None
    (wt / dst).parent.mkdir(parents=True, exist_ok=True)
    vault.git("mv", rel, dst, cwd=wt)
    _rewrite_meta(wt / dst, {"last_confirmed": today, "updated": today}, drop=("retired", "retired_from", "retired_reason", "retired_by"))
    return dst


def propose_unused(vault: Vault, engine: Engine, repo: str, now: datetime | None = None) -> list[str]:
    """Retire by use: every `test-howto` note that no step opened, cited or inlined in `UNUSED_DAYS` days (counters
    `last_used`; "shown" has no date) and that is itself older than that is moved to `retired/` in the pending
    worktree. It waits for approval in the pending diff. A note of any other kind is never proposed. Call under the
    vault's run lock. Returns the note ids proposed."""
    now = now or datetime.now(timezone.utc)
    horizon = now - timedelta(days=UNUSED_DAYS)
    use = brain_usage.counters(engine)
    proposed: list[str] = []
    wt: Path | None = None
    for nid, meta, _body in repo_notes(vault, repo):
        if str(meta.get("kind") or "").strip() != RETIRABLE_BY_USE:
            continue
        last = _aware(use[nid].last_used) if nid in use else None
        if last is not None and last > horizon:
            continue
        if _age(meta, now) is None or _age(meta, now) < timedelta(days=UNUSED_DAYS):  # type: ignore[operator]
            continue  # new, or no date: not enough time to have been used
        if brain_judged.retirement_dropped(vault, f"{nid}.md", now):
            continue  # the judge (Auto approval) kept it lately: no daily proposal to pay for again
        wt = wt or vault.ensure_pending()
        if not (wt / f"{nid}.md").is_file():
            continue  # already moved or deleted on the pending branch
        retire_note(vault, wt, f"{nid}.md", f"No step was shown or opened it in {UNUSED_DAYS} days.", now.date().isoformat(), "use")
        proposed.append(nid)
    if proposed:
        vault.commit_pending(f"Propose retiring {len(proposed)} unused how-to note(s) of {repo}")
    return proposed


def _age(meta: dict, now: datetime) -> timedelta | None:
    """Time since the note was last written, verified, confirmed or restored: the most recent of those dates."""
    ages: list[timedelta] = []
    for key in ("updated", "verified", "last_confirmed"):
        try:
            ages.append(now - datetime.fromisoformat(str(meta[key])[:10]).replace(tzinfo=timezone.utc))
        except (KeyError, ValueError):
            continue
    return min(ages) if ages else None


def list_retired(vault: Vault, repo: str) -> list[BrainRetiredNote]:
    """The merged notes in the repo's `retired/` folder, newest first."""
    folder = vault.path / "repos" / repo / RETIRED_DIR
    out: list[BrainRetiredNote] = []
    for p in sorted(folder.glob("*.md")) if folder.is_dir() else []:
        meta, body = split_frontmatter(p.read_text(encoding="utf-8", errors="replace"))
        rel = p.relative_to(vault.path).as_posix()
        out.append(BrainRetiredNote(
            id=rel[:-3], path=rel, title=brain._title_of(body, rel), kind=str(meta.get("kind") or ""),  # noqa: SLF001
            retired=str(meta["retired"])[:10] if meta.get("retired") else None, reason=str(meta.get("retired_reason") or ""),
            restore_to=_restore_target(rel, meta),
        ))
    out.sort(key=lambda n: (n.retired or "", n.path), reverse=True)
    return out


def _restore_target(rel: str, meta: dict) -> str:
    repo = brain._repo_of_path(rel)  # noqa: SLF001
    origin = str(meta.get("retired_from") or "")
    if origin.startswith(f"repos/{repo}/") and ".." not in origin and not brain.is_retired(origin) and origin.endswith(".md"):
        return origin
    return f"repos/{repo}/gotchas/{Path(rel).name}"


def restore(vault: Vault, note_id: str) -> str:
    """Bring a retired note back to the folder it came from, and into the index. Raises `BrainNotFound` when `note_id`
    is not a retired note and `BrainError` when its old path is taken. Returns the new path."""
    rel = note_id.removesuffix(".md") + ".md"
    if ".." in rel or not brain.is_retired(rel):
        raise brain.BrainNotFound(f"{note_id} is not a retired note")
    with vault.lock:
        vault.ensure()
        vault._ensure_main()  # noqa: SLF001
        src = vault.path / rel
        if not src.is_file():
            raise brain.BrainNotFound(f"{note_id} is not a retired note")
        meta, _ = split_frontmatter(src.read_text(encoding="utf-8", errors="replace"))
        dst = _restore_target(rel, meta)
        if (vault.path / dst).exists():
            raise BrainError(f"cannot restore: {dst} already exists")
        (vault.path / dst).parent.mkdir(parents=True, exist_ok=True)
        vault.git("mv", rel, dst)
        today = datetime.now(timezone.utc).date().isoformat()  # a restored note is not "unused" again for 30 days
        _rewrite_meta(vault.path / dst, {"last_confirmed": today, "updated": today}, drop=("retired", "retired_from", "retired_reason", "retired_by"))
        vault.git("add", "--", dst)
        vault.git("commit", "-q", "-m", f"Restore {dst}")
        brain_gen.regenerate(vault, [brain._repo_of_path(dst)])  # noqa: SLF001 - also rebuilds the index
        return dst
