"""The librarian: a runtime-owned agent task that compiles raw entries into notes on the brain's pending branch.

docs/brain.md §4, §7. One run per vault at a time: the pending worktree is shared by every repo and by every mifal
process using the vault, so a run holds the vault's asyncio lock and its file lock (`Vault.try_run_lock`) throughout.
Never runs an agent when nothing is waiting, writes only in its own vault worktree (the path guard's cwd) and reads raw
entries through `read_dirs`. Raw entries count as ingested only once their notes are committed to the pending branch.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import brain, brain_index, envvars
from ..brain import HUB_MAX_WORDS, Vault
from ..schemas import BrainRawEntry
from ..util import utc_now_iso
from . import learning_gate
from .paths import OUTPUT_MD, PROMPT_MD
from .ports import AgentRequest, AgentResult
from .redact import Redactor, allowed_values
from .trace import TraceWriter

if TYPE_CHECKING:  # pragma: no cover
    from .executor import ExecEnv

log = logging.getLogger("mifal.librarian")

LIBRARIAN_MAX_TURNS = 30
LIBRARIAN_TIMEOUT_S = 900
LIBRARIAN_BUDGET_USD = 2.0
#: a lint run whose problems are exactly the ones the last lint run was given (and nothing new is waiting) is skipped
#: for this long: the librarian could not fix them, so another agent run would only rewrite the same notes again
LINT_RETRY_S = 7 * 86400
LINT_MEMO = ".lint-last.json"  # under raw/ (untracked): {repo: {"problems": [...], "at": epoch seconds}}
LIBRARIAN_TOOLS = ["Read", "Edit", "Write", "Glob", "Grep"]
_CAP_RAW = 6000
_CAP_TOTAL = 40_000

_tasks: set[asyncio.Task[Any]] = set()
_locks: dict[str, asyncio.Lock] = {}
_vault_locks: dict[str, asyncio.Lock] = {}
RUN_LOCK_POLL_S = 1.0

SYSTEM_PROMPT = (
    "You are the librarian of a knowledge vault (an Obsidian-style folder of markdown notes). You compile new raw "
    "entries into linked notes. Your working directory IS the vault: edit files there.\n\n"
    "Rules:\n"
    "- Follow BRAIN.md (conventions, frontmatter: type, repos, sources, verified, updated, team).\n"
    "- Every new or changed note has a `kind` in its frontmatter, exactly one of: `decision` (a choice and its reason: "
    "\"we use X because Y\"), `convention` (a rule the code follows), `architecture` (how parts fit together), "
    "`environment` (setup of the machine, tools, sandbox), `flaky-test` (a test that fails at random) or `test-howto` "
    "(how to set up one test, fixture or fake). Copy it from the digest's learning; when it has none, pick the closest.\n"
    "- `trigger` in the frontmatter is exactly one of `failure`, `repair`, `answer`, `observation`: never free text. "
    "A note that is refused for a bad `trigger` or `kind` is not written.\n"
    "- Every new or changed note must have `why` (why it was added) and `solves` (what problem it solves for the "
    "reader) in its frontmatter. Write each as one or two plain sentences for a non-technical reviewer, with no "
    "internal jargon.\n"
    "- Raw entries are sources, not notes: read them from the brief, never edit them.\n"
    "- One fact per note under repos/<owner>/<name>/{gotchas,conventions,decisions}/ or topics/. Merge with an existing "
    "note instead of duplicating it. Put the raw entry ids in `sources`.\n"
    "- Write ONLY to repos/<owner>/<name>/{gotchas,conventions,decisions}/, topics/, repos/<owner>/<name>/_hub.md, "
    "index.md and log.md. Never at the vault root and never in a top-level gotchas/ folder: any other path is rejected "
    "and removed before the commit.\n"
    "- Keep repos/<owner>/<name>/_hub.md (the briefing agents read first) UNDER 1,500 words: rewrite it, do not append.\n"
    "- Every note must be linked from index.md (`[[link]]`, type, one-line summary) and have at least one backlink.\n"
    "- Write a note only for a fact listed under \"Proposed learnings\" in a digest: those already cleared the bar "
    "(a failure, repair or answer, or an observation seen in two runs) and their evidence was checked. Never write a "
    "note from the plain step list, and never from the \"Dropped learnings\" or \"Candidates waiting\" lists.\n"
    "- Put the evidence of each learning in the note body under an `Evidence:` line (the items as given, so a reader "
    "can check them) and in the frontmatter: `evidence` (list), `trigger`, `runs` (how many runs saw it). When a "
    "digest confirms a fact an existing note already states, merge it, add the evidence and set `verified` to "
    "today.\n"
    "- Give each new note `paths` in its frontmatter: the globs of the code it applies to (for example "
    "`server/src/mifal/brain*.py`). Leave `paths` out for a general note. The runtime puts a note in a step's prompt "
    "when the step touches those files.\n"
    "- Lint problems named \"cites missing code\" mean the note cites a file or symbol that is gone from the repo: "
    "update the note to the current code, or remove it, and drop the evidence that no longer holds.\n"
    "- List every expired candidate (\"Candidates expired\") in log.md, one line each.\n"
    "- Append one line to log.md for what you changed and why.\n"
    "- You have no shell: look with Read, Glob and Grep, change files with Write and Edit (one call per file).\n"
    "- Never write secrets, tokens or values of environment variables. Never touch how-to-run.md (generated).\n"
    "- Notes about rejected earlier notes (feedback entries) tell you what the user did not want: respect them.\n"
    "Finish with a short summary of what you changed."
)


KINDS_SYSTEM_PROMPT = (
    "You are the librarian of a knowledge vault (an Obsidian-style folder of markdown notes). Your working directory "
    "IS the vault. This is a one-time pass: give every listed note a `kind`.\n\n"
    "Rules:\n"
    "- Add `kind: <value>` to the frontmatter of each listed note, exactly one of: `decision` (a choice and its "
    "reason), `convention` (a rule the code follows), `architecture` (how parts fit together), `environment` (setup of "
    "the machine, tools, sandbox), `flaky-test` (a test that fails at random) or `test-howto` (how to set up one test, "
    "fixture or fake).\n"
    "- Change nothing else: not the body, not other frontmatter fields, not index.md, not _hub.md, not log.md. If a "
    "note has `trigger` set to free text, replace it with the closest of `failure`, `repair`, `answer`, `observation`.\n"
    "- Read each note before you decide. You have no shell: use Read, Glob, Grep, Edit and Write (one call per file).\n"
    "Finish with a short summary."
)
KINDS_MAX_NOTES = 150


@dataclass
class LibrarianResult:
    status: str  # "skipped" | "updated" | "unchanged" | "failed"
    detail: str = ""


def repo_lock(repo: str) -> asyncio.Lock:
    return _locks.setdefault(repo, asyncio.Lock())


@contextlib.asynccontextmanager
async def vault_run_lock(vault: Vault) -> AsyncIterator[None]:
    """Exclusive use of the vault's pending worktree: in this process (asyncio lock) and across processes (flock)."""
    async with _vault_locks.setdefault(str(vault.path.resolve()), asyncio.Lock()):
        while (fd := await asyncio.to_thread(vault.try_run_lock)) is None:
            await asyncio.sleep(RUN_LOCK_POLL_S)
        try:
            yield
        finally:
            vault.release_run_lock(fd)


def repo_name(env: ExecEnv) -> str | None:
    """owner/name of the repo: the configured one, else from the remote host."""
    if env.settings.repo:
        return env.settings.repo
    remote = env.ports.github
    if remote is None:
        return None
    try:
        return remote.repo().full_name
    except Exception as exc:  # noqa: BLE001
        log.info("librarian: cannot tell the repo: %s", exc)
        return None


def vault_of(env: ExecEnv) -> Vault:
    return Vault(brain.brain_dir(env.settings.brain_dir))


def _redactor(env: ExecEnv) -> Redactor:
    try:
        return Redactor(extra_values=allowed_values(envvars.allowed_env(env.project)))
    except Exception:  # noqa: BLE001
        return Redactor()


def build_kinds_brief(repo: str, notes: list[Any]) -> str:
    """The one-time pass: every note of the repo without a `kind` (id, title, summary)."""
    lines = [f"- {n.path} - {n.title}: {n.summary}"[:300] for n in notes[:KINDS_MAX_NOTES]]
    more = f"\n({len(notes) - KINDS_MAX_NOTES} more notes wait for the next pass.)" if len(notes) > KINDS_MAX_NOTES else ""
    return (
        f"# Give every note of {repo} a kind\n\nRepo: {repo}\n\n## Notes without a kind\n" + "\n".join(lines) + more
        + "\n\nAdd `kind` to each one now."
    )


def build_brief(
    vault: Vault, repo: str, entries: list[BrainRawEntry], problems: list[str], expired: list[dict[str, Any]] | None = None,
) -> str:
    hub = vault.read_note(f"repos/{repo}/_hub.md")
    parts = [f"# Update the brain for {repo}", f"Repo: {repo}", f"Hub: repos/{repo}/_hub.md ({HUB_MAX_WORDS} words max)"]
    parts.append(
        f"Write only to `repos/{repo}/gotchas/`, `repos/{repo}/conventions/`, `repos/{repo}/decisions/`, `topics/`, "
        f"`repos/{repo}/_hub.md`, `index.md` and `log.md`. A note written anywhere else is rejected and removed."
    )
    parts.append("## BRAIN.md\n" + vault.read_note("BRAIN.md")[:4000])
    parts.append("## index.md\n" + vault.read_note("index.md")[:8000])
    parts.append("## Current _hub.md\n" + (hub[:8000] or "(none yet: create it)"))
    if problems:
        parts.append("## Lint problems to fix\n" + "\n".join(f"- {p}" for p in problems[:60]))
    if expired:
        parts.append("## Candidates expired (list each in log.md)\n" + "\n".join(
            f"- {c.get('title', '')} (first seen {str(c.get('first_seen', ''))[:10]})" for c in expired))
    used = 0
    raw_parts = []
    for e in entries:
        text = f"### RAW {e.id}\nkind: {e.kind}\ntitle: {e.title}\n\n{e.body_md[:_CAP_RAW]}"
        used += len(text)
        if used > _CAP_TOTAL:
            raw_parts.append(f"### RAW {e.id}\n(too long for this batch; it stays waiting)")
            break
        raw_parts.append(text)
    parts.append("## New raw entries\n" + ("\n\n".join(raw_parts) or "(none: lint only)"))
    parts.append("Compile them now.")
    return "\n\n".join(parts)


def _hub_words(wt: Path, repo: str) -> int:
    try:
        return brain.word_count((wt / "repos" / repo / "_hub.md").read_text(encoding="utf-8"))
    except OSError:
        return 0


def _redact_changed(vault: Vault, wt: Path, red: Redactor) -> None:
    for line in vault.git("status", "--porcelain", "-uall", cwd=wt).splitlines():
        rel = line[3:].strip().strip('"')
        if rel.endswith(".md") and (wt / rel).is_file():
            text = (wt / rel).read_text(encoding="utf-8", errors="replace")
            clean = red.text(text)
            if clean != text:
                (wt / rel).write_text(clean, encoding="utf-8")


def _enforce_hub_cap(wt: Path, repo: str) -> None:
    hub = wt / "repos" / repo / "_hub.md"
    if not hub.is_file() or _hub_words(wt, repo) <= HUB_MAX_WORDS:
        return
    meta, body = brain.split_frontmatter(hub.read_text(encoding="utf-8"))
    cut = brain.truncate_words(body, HUB_MAX_WORDS - 20)
    hub.write_text(brain.make_note(meta, cut) if meta else cut, encoding="utf-8")


async def run_librarian(env: ExecEnv, repo: str, mode: str = "ingest") -> LibrarianResult:
    """Compile the waiting raw entries of `repo` (mode "ingest") or fix lint problems ("lint")."""
    vault = vault_of(env)
    async with repo_lock(repo):
        try:
            await asyncio.to_thread(vault.ensure)
            async with vault_run_lock(vault):
                return await _run_locked(env, vault, repo, mode)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the librarian never fails a run
            log.warning("librarian for %s failed: %s", repo, exc)
            return LibrarianResult("failed", str(exc) or type(exc).__name__)
        finally:
            try:
                env.bus.brain()
            except Exception:  # noqa: BLE001
                pass


def _memo_path(vault: Vault) -> Path:
    return vault.path / "raw" / LINT_MEMO


def _read_memo(vault: Vault) -> dict[str, Any]:
    try:
        data = json.loads(_memo_path(vault).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _remember_lint(vault: Vault, repo: str, problems: list[str], key: str | None = None) -> None:
    memo = _read_memo(vault)
    memo[key or repo] = {"problems": sorted(problems), "at": time.time()}
    try:
        _memo_path(vault).parent.mkdir(parents=True, exist_ok=True)
        _memo_path(vault).write_text(json.dumps(memo, indent=1), encoding="utf-8")
    except OSError as exc:  # best effort: without the memo the next lint just runs
        log.info("librarian: cannot write the lint memo: %s", exc)


def _kinds_key(repo: str) -> str:
    return f"{repo}#kinds"


def plan(
    vault: Vault, repo: str, mode: str, repo_root: Path | None = None,
) -> tuple[list[BrainRawEntry], list[str], str | None]:
    """What a run would do: (waiting entries, lint problems, skip reason or None). `repo_root` (toggle
    `mifal-153-brain-evidence`): the repo's checkout, so lint checks the notes' evidence against its main branch."""
    if mode == "kinds":
        missing = brain_index.notes_without_kind(vault, repo)
        if not missing:
            return [], [], "Nothing new: every note of this repo already has a kind."
        if vault.pending(repo).notes:  # the pass reads the merged vault: wait for the open diff to be approved
            return [], [], "Nothing new: a pending change is waiting for approval; the kind pass runs after it."
        found = [f"{n.path} has no kind" for n in missing]
        last = _read_memo(vault).get(_kinds_key(repo)) or {}
        if last.get("problems") == sorted(found) and time.time() - float(last.get("at") or 0) < LINT_RETRY_S:
            return [], found, "Nothing new: the kind pass already tried these notes."
        return [], found, None
    entries = vault.waiting(repo)
    problems: list[str] = []
    if mode == "lint":
        found = brain_index.lint(vault, repo_root, repo, bump=True)
        problems = [p for p in found if f"repos/{repo}/" in p or "index.md" in p or "topics/" in p or "outside the vault layout" in p]
    if not entries and not problems:
        return entries, problems, "Nothing new: no raw entries are waiting and the brain has no lint problems."
    if not entries:
        last = _read_memo(vault).get(repo) or {}
        if last.get("problems") == sorted(problems) and time.time() - float(last.get("at") or 0) < LINT_RETRY_S:
            return entries, problems, (
                "Nothing new: the only lint problems are the ones the last run already tried to fix "
                f"({len(problems)}). It runs again when new entries arrive or the problems change."
            )
    return entries, problems, None


def nothing_qualified(entries: list[BrainRawEntry]) -> bool:
    """True when every waiting entry is a run digest without a "## Proposed learnings" section (the gate let nothing
    through): the librarian has nothing to write. Any other entry kind (feedback, a session, an inbox note) goes to the
    agent."""
    return bool(entries) and all(e.kind == "run" and "## Proposed learnings" not in e.body_md for e in entries)


def _skip_nothing_qualified(vault: Vault, repo: str, entries: list[BrainRawEntry]) -> None:
    """No agent run: write the log.md line on the pending branch and mark the entries ingested."""
    wt = vault.ensure_pending()
    log_md = wt / "log.md"
    try:
        text = log_md.read_text(encoding="utf-8")
    except OSError:
        text = "# Log\n\nWhat changed, when, why (newest last).\n"
    line = f"- {utc_now_iso()[:10]} ingest {repo}: {len(entries)} raw entries, nothing qualified (no agent run)"
    log_md.write_text(text.rstrip("\n") + "\n" + line + "\n", encoding="utf-8")
    vault.commit_pending(f"Librarian: {repo} ({len(entries)} raw entries, nothing qualified)")
    vault.mark_ingested([e.id for e in entries])


async def _run_locked(env: ExecEnv, vault: Vault, repo: str, mode: str) -> LibrarianResult:
    gating = learning_gate.enabled(env.project.home)  # toggle mifal-153-brain-evidence
    entries, problems, skip = await asyncio.to_thread(plan, vault, repo, mode, env.project.root if gating else None)
    expired = await asyncio.to_thread(learning_gate.expire, vault) if gating else []
    if skip is not None and expired:
        skip = None  # expired candidates still go to log.md
    if skip is not None:
        return LibrarianResult("skipped", skip)
    if gating and mode == "ingest" and not problems and not expired and nothing_qualified(entries):
        await asyncio.to_thread(_skip_nothing_qualified, vault, repo, entries)
        return LibrarianResult("skipped", "nothing qualified")
    wt = await asyncio.to_thread(vault.ensure_pending)
    run_dir = env.project.root / ".mifal" / "runtime" / "librarian" / utc_now_iso().replace(":", "")
    run_dir.mkdir(parents=True, exist_ok=True)
    red = _redactor(env)
    kinds = mode == "kinds"
    system = KINDS_SYSTEM_PROMPT if kinds else SYSTEM_PROMPT
    if kinds:
        prompt = build_kinds_brief(repo, await asyncio.to_thread(brain_index.notes_without_kind, vault, repo))
    else:
        prompt = build_brief(vault, repo, entries, problems, expired)
    red.write_text(run_dir / PROMPT_MD, system + "\n\n---\n\n" + prompt)
    writer = TraceWriter(run_dir, red)
    try:
        for attempt in (1, 2):
            req = AgentRequest(
                step_dir=run_dir, cwd=wt, role="librarian", agent_file=None, node_name="Librarian",
                system_prompt=system, prompt=prompt, model=env.settings.default_model,
                tools=list(LIBRARIAN_TOOLS), max_turns=LIBRARIAN_MAX_TURNS, timeout_s=LIBRARIAN_TIMEOUT_S,
                max_budget_usd=LIBRARIAN_BUDGET_USD, read_dirs=[vault.path / "raw"], effort="low",
                attempt=attempt, ticket=f"brain-{repo}",
            )
            result: AgentResult = await env.ports.agents.run(req, writer.sink)
            if result.status != "ok":
                raise RuntimeError(result.error or f"The librarian ended with status {result.status}")
            red.write_text(run_dir / OUTPUT_MD, result.text)
            strays = await asyncio.to_thread(brain.stray_notes, vault, wt, repo)
            hub_over = _hub_words(wt, repo) > HUB_MAX_WORDS and not kinds
            bad = await asyncio.to_thread(brain.invalid_frontmatter, vault, wt, repo)
            if not hub_over and not strays and not bad:
                break
            if bad:
                if attempt == 2:
                    await asyncio.to_thread(brain.revert_files, vault, wt, [b.split(":", 1)[0] for b in bad])
                    raise RuntimeError("librarian output refused: " + "; ".join(bad[:5]))
                prompt += (
                    "\n\nThese notes have a bad frontmatter value. Fix each one now (`trigger` is exactly one of "
                    "failure, repair, answer, observation; `kind` is exactly one of "
                    + ", ".join(brain.NOTE_KINDS) + "):\n" + "\n".join(f"- {b}" for b in bad)
                )
            if hub_over:
                prompt += f"\n\nThe _hub.md you wrote is over {HUB_MAX_WORDS} words. Shorten it now."
            if strays:
                prompt += (
                    "\n\nYou wrote these files outside the allowed folders: " + ", ".join(strays) + ". Move each to "
                    f"repos/{repo}/{{gotchas,conventions,decisions}}/ or topics/ (and delete the stray file)."
                )
    finally:
        writer.close()
    removed = await asyncio.to_thread(brain.remove_strays, vault, wt, repo)
    if removed:
        log.warning("librarian for %s wrote outside the allowed folders; removed: %s", repo, ", ".join(removed))
    await asyncio.to_thread(_enforce_hub_cap, wt, repo)
    await asyncio.to_thread(_redact_changed, vault, wt, red)
    committed = await asyncio.to_thread(vault.commit_pending, f"Librarian: {repo} ({len(entries)} raw entries)")
    if problems:  # the agent finished: remember what it was asked to fix (a failed run is retried)
        await asyncio.to_thread(_remember_lint, vault, repo, problems, _kinds_key(repo) if kinds else None)
    if committed:
        await asyncio.to_thread(vault.mark_ingested, [e.id for e in entries])
        return LibrarianResult("updated")
    # nothing written: keep the entries waiting so the next run sees them again (an agent that wrote nothing,
    # for whatever reason, must not make them count as compiled)
    pend = await asyncio.to_thread(vault.pending)
    if not pend.notes:
        await asyncio.to_thread(vault.discard_pending)
    return LibrarianResult("unchanged", f"{len(entries)} raw entries still waiting" if entries else "")


def schedule(env: ExecEnv, repo: str | None = None, mode: str = "ingest") -> asyncio.Task[LibrarianResult] | None:
    """Run the librarian in a background task tied to the runtime (like the retro)."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return None
    name = repo or repo_name(env)
    if not name:
        return None
    task = loop.create_task(run_librarian(env, name, mode), name=f"librarian-{name}")
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    owner = getattr(env, "background", None)
    if owner is not None:
        owner.add(task)
        task.add_done_callback(owner.discard)
    return task


async def wait_idle() -> None:
    while _tasks:
        await asyncio.gather(*list(_tasks), return_exceptions=True)
