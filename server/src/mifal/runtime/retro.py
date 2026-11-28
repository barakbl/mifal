"""Post-run retro: one cheap agent call that proposes reusable learnings (docs/repo-knowledge.md §9).

S1 calls `schedule(executor)` right after `_finish` (issue/feedback runs that succeeded or failed).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from .. import brain
from ..knowledge import KnowledgeStore
from ..schemas import RetroOutput, RetroRecord, RunRecord
from ..settings import load_settings
from ..util import utc_now_iso
from . import librarian, roles
from .brief import Brief
from .paths import OUTPUT_MD, PROMPT_MD, TRACE_JSONL, RuntimePaths
from .ports import AgentRequest, AgentResult
from .redact import Redactor, default_redactor
from .runindex import save_record
from .trace import TraceWriter

if TYPE_CHECKING:  # pragma: no cover
    from .executor import RunExecutor

log = logging.getLogger("mifal.retro")

RETRO_DIR = "retro"  # runs/<seq>/retro/
MAX_LEARNINGS = 5
RETRO_MAX_TURNS = 4
RETRO_TIMEOUT_S = 300
RETRO_BUDGET_USD = 1.0
_CAP_SUMMARY = 1200
_CAP_TAIL = 1500
_CAP_LEARNINGS = 2500
_CAP_TITLES = 150
_LEARNINGS_RE = re.compile(r"^#{1,6}\s*Learnings\s*$", re.IGNORECASE | re.MULTILINE)
_NEXT_HEADING_RE = re.compile(r"^#{1,6}\s", re.MULTILINE)

#: strong references to the running retro tasks (an asyncio task is otherwise only weakly held)
_tasks: set[asyncio.Task[None]] = set()

SYSTEM_PROMPT = (
    "You are the retro of a software factory. You read the log of one finished run and propose a few reusable "
    "facts about WORKING IN THIS REPOSITORY that a future agent would want to know before starting.\n\n"
    "Rules:\n"
    "- Reusable, repo-level facts only: how to install, run, test, set up, and traps to avoid. Never task details, "
    "never what the issue was about, never code you would write.\n"
    "- At most 5 learnings; zero is a fine answer. Skip anything in the list of already known titles.\n"
    "- Each learning has a short title, a body in Markdown (a few lines), and a destination: `memory` for anything "
    "private (hosts, deploy steps, personal config, the existence of secrets), `claude_md` otherwise.\n"
    "- Never include secret values, tokens or passwords.\n"
    f"- {roles.STRUCTURED_RULE}\n"
    "Reply with the structured result only."
)


def wants_retro(record: RunRecord, learn_from_runs: bool) -> bool:
    """issue/feedback run, status succeeded|failed, learn_from_runs."""
    return learn_from_runs and record.kind in ("issue", "feedback") and record.status in ("succeeded", "failed")


def _read(path: Path, cap: int) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return text if len(text) <= cap else text[:cap] + "\n…(truncated)"


def _tail(path: Path, cap: int) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return text if len(text) <= cap else "…(truncated)\n" + text[-cap:]


def _learnings_section(output: str) -> str:
    m = _LEARNINGS_RE.search(output)
    if m is None:
        return ""
    rest = output[m.end():]
    nxt = _NEXT_HEADING_RE.search(rest)
    return (rest[: nxt.start()] if nxt else rest).strip()[:_CAP_LEARNINGS]


def _step_lines(record: RunRecord, run_dir: Path) -> tuple[list[str], list[str], list[str]]:
    steps: list[str] = []
    fails: list[str] = []
    learn: list[str] = []
    for s in sorted(record.steps, key=lambda s: s.index):
        summary = " ".join(s.summary.split())[:_CAP_SUMMARY]
        steps.append(f"- {s.node_name} ({s.node_type}): {s.status}{' - ' + summary if summary else ''}")
        step_dir = run_dir / "steps" / s.id
        if s.node_type == "check" and s.status == "failed":
            cat = f", {s.failure_category} failure" if s.failure_category else ""
            tail = _tail(step_dir / (s.files.stdout or "stdout.log"), _CAP_TAIL) or _tail(
                step_dir / (s.files.stderr or "stderr.log"), _CAP_TAIL
            )
            fails.append(f"### {s.node_name}{cat}\n```\n{tail.strip()}\n```")
        if s.node_type == "repair" and s.repair is not None:
            out = s.repair.output
            what = s.repair.applied_summary or (out.diagnosis_md if out else "")
            fails.append(f"### {s.node_name} (repair)\n{' '.join(what.split())[:_CAP_SUMMARY]}")
        if s.node_type == "agent":
            section = _learnings_section(_read(step_dir / (s.files.output or OUTPUT_MD), 40_000))
            if section:
                learn.append(f"### {s.node_name}\n{section}")
    return steps, fails, learn


def build_retro_brief(record: RunRecord, run_dir: Path, existing_titles: list[str]) -> Brief:
    steps, fails, learn = _step_lines(record, run_dir)
    title = record.issue.title if record.issue else "(no issue)"
    parts = [
        f"# Run {record.ticket}/{record.seq} ({record.kind}, {record.status})",
        f"Issue: {title}",
        "## Steps\n" + ("\n".join(steps) or "(none)"),
    ]
    if record.error is not None:
        parts.append(f"## Run error\n{record.error.message[:_CAP_SUMMARY]}")
    if fails:
        parts.append("## Failures and repairs\n" + "\n\n".join(fails))
    if learn:
        parts.append("## Learnings the agents wrote down\n" + "\n\n".join(learn))
    titles = [f"- {t[:_CAP_TITLES]}" for t in existing_titles[:80]]
    parts.append("## Already known titles (do not repeat)\n" + ("\n".join(titles) or "(none)"))
    parts.append("Propose the learnings now.")
    return Brief(system_prompt=SYSTEM_PROMPT, prompt="\n\n".join(parts))


def parse_retro(structured: dict[str, Any] | None) -> RetroOutput | None:
    if not isinstance(structured, dict):
        return None
    try:
        out = RetroOutput.model_validate(structured)
    except ValidationError:
        learnings = structured.get("learnings")
        if not isinstance(learnings, list):  # try the valid part when the list is too long
            return None
        try:
            return RetroOutput.model_validate({"learnings": learnings[:MAX_LEARNINGS]})
        except ValidationError:
            return None
    return out


def _retro_schema() -> dict[str, Any]:
    ready = getattr(roles, "RETRO_SCHEMA", None)
    return ready if isinstance(ready, dict) else roles._schema_of(RetroOutput)  # noqa: SLF001


_SEARCH_MARK = "brain search"


def brain_use(trace: Path, vault: Path | None) -> tuple[int, int, list[str]]:
    """(vault reads, brain searches, notes read) of one step trace: tool calls whose input mentions the vault path
    or `mifal brain search`. A missing or unreadable trace counts as no use."""
    forms = {str(vault), str(vault.resolve())} if vault is not None else set()
    reads = searches = 0
    notes: list[str] = []
    try:
        lines = trace.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return 0, 0, []
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict) or e.get("kind") != "tool_use" or not isinstance(e.get("input"), dict):
            continue
        text = json.dumps(e["input"], ensure_ascii=False)
        if _SEARCH_MARK in text and "mifal" in text:
            searches += 1
        elif any(f in text for f in forms):
            reads += 1
            for key in ("file_path", "path"):
                value = e["input"].get(key)
                if isinstance(value, str):
                    for f in forms:
                        if value.startswith(f):
                            note = value[len(f):].lstrip("/")
                            if note and note not in notes:
                                notes.append(note)
    return reads, searches, notes


def _brain_use_lines(record: RunRecord, run_dir: Path, vault: Path | None) -> list[str]:
    out: list[str] = []
    for s in sorted(record.steps, key=lambda s: s.index):
        if s.node_type != "agent":
            continue
        reads, searches, notes = brain_use(run_dir / "steps" / s.id / (s.files.trace or TRACE_JSONL), vault)
        line = f"- {s.node_name}: {reads} vault read(s), {searches} brain search(es)"
        out.append(line + (f"; notes: {', '.join(notes[:10])}" if notes else ""))
    return out


def _review_depth_lines(record: RunRecord) -> list[str]:
    """Per reviewer: tool calls, files read outside the diff, shallow yes/no (issue #25); skipped ones say so."""
    out: list[str] = []
    for s in sorted(record.steps, key=lambda s: s.index):
        if s.node_type != "agent" or s.role != "reviewer":
            continue
        if s.status == "skipped":
            out.append(f"- {s.node_name}: skipped ({s.summary})")
        elif s.depth is not None:
            out.append(
                f"- {s.node_name}: {s.depth.tool_calls} tool call(s), {len(s.depth.files_outside)} file(s) read "
                f"outside the diff, shallow: {'yes' if s.shallow else 'no'}"
            )
    return out


def run_digest(record: RunRecord, run_dir: Path, learnings: list[Any], vault: Path | None = None) -> str:
    """The raw digest of a run (docs/brain.md §3): steps, check failures, repairs, review summaries, learnings."""
    steps, fails, learn = _step_lines(record, run_dir)
    reviews = [
        f"- {s.node_name}: {' '.join(s.summary.split())[:_CAP_SUMMARY]}"
        for s in sorted(record.steps, key=lambda s: s.index) if s.node_type == "reviewer" and s.summary
    ]
    title = record.issue.title if record.issue else "(no issue)"
    parts = [f"# Run {record.ticket}/{record.seq} ({record.kind}, {record.status})", f"Issue: {title}",
             "## Steps\n" + ("\n".join(steps) or "(none)")]
    if record.error is not None:
        parts.append(f"## Run error\n{record.error.message[:_CAP_SUMMARY]}")
    if fails:
        parts.append("## Check failures and repairs\n" + "\n\n".join(fails))
    if reviews:
        parts.append("## Review answers\n" + "\n".join(reviews))
    if learn:
        parts.append("## Learnings the agents wrote down\n" + "\n\n".join(learn))
    use = _brain_use_lines(record, run_dir, vault)
    if use:
        parts.append("## Brain use\n" + "\n".join(use))
    depth = _review_depth_lines(record)
    if depth:
        parts.append("## Review depth\n" + "\n".join(depth))
    if learnings:
        parts.append("## Proposed learnings\n" + "\n\n".join(
            f"### {d.title} ({d.destination})\n{d.body_md}" for d in learnings))
    return "\n\n".join(parts)


def write_run_digest(executor: RunExecutor, learnings: list[Any], redactor: Redactor, *, wake: bool = True) -> None:
    """Write the run's raw digest into the brain (redacted) and, with `wake`, wake the librarian. Never raises."""
    r, env = executor.record, executor.env
    try:
        repo = librarian.repo_name(env)
        vault = librarian.vault_of(env)
        body = run_digest(r, executor.paths.run_dir(r.ticket, r.seq), learnings, vault.path)
        vault.write_raw(
            "run", f"{r.ticket} {r.issue.title if r.issue else r.kind}", body, repo=repo, redactor=redactor,
            stem=f"{(r.finished_at or utc_now_iso())[:10]}-{brain.repo_slug(repo or 'repo')}-{r.ticket}-{r.seq}",
        )
        env.bus.brain()
        if wake:
            librarian.schedule(env, repo)
    except Exception:  # noqa: BLE001 - the brain never fails the retro
        log.exception("could not write the raw digest of run %s/%s", r.ticket, r.seq)


def _persist(executor: RunExecutor) -> None:
    """Save the retro without touching the GitHub status comment (the run is already finished).

    The run finished before the retro, so others may have saved the record since: sync records a PR merged by hand,
    the merge stage stores the rebased `verified_sha`. The executor's copy (the retro's working copy) does not have
    those, so only what the retro owns (`retro`, `cost_usd`, `tokens`) goes onto the record as it is on disk now;
    saving the old copy would undo them."""
    r = executor.record
    try:
        current = executor.env.index.load(r.ticket, r.seq)
    except (OSError, ValueError) as exc:  # unreadable: the executor's copy is the best there is
        log.warning("retro: could not reload run %s/%s, saving its own copy: %s", r.ticket, r.seq, exc)
        current = r
    else:
        current.retro, current.cost_usd, current.tokens = r.retro, r.cost_usd, r.tokens
    save_record(executor.paths, current)
    executor.env.index.upsert(current)
    executor.env.bus.run(current.ticket, current.seq)


async def run_retro(executor: RunExecutor) -> None:
    """The retro of a finished run (awaitable; `schedule` runs it in the background)."""
    r, env = executor.record, executor.env
    paths: RuntimePaths = executor.paths
    retro_dir = paths.run_dir(r.ticket, r.seq) / RETRO_DIR
    store = KnowledgeStore(env.project, env.bus.knowledge)
    redactor: Redactor = getattr(executor, "redactor", None) or default_redactor()
    if r.retro is None or r.retro.status != "running":
        r.retro = RetroRecord(status="running")
        _persist(executor)
    # the digest is built from the run record, so every finished run gets one; only its learnings need the agent
    digested = False
    try:
        retro_dir.mkdir(parents=True, exist_ok=True)
        brief = build_retro_brief(r, paths.run_dir(r.ticket, r.seq), store.existing_titles())
        redactor.write_text(retro_dir / PROMPT_MD, brief.system_prompt + "\n\n---\n\n" + brief.prompt)
        writer = TraceWriter(retro_dir, redactor)
        req = AgentRequest(
            step_dir=retro_dir, cwd=retro_dir, role="retro", agent_file=None, node_name="Retro",
            system_prompt=brief.system_prompt, prompt=brief.prompt, model=env.settings.default_model, tools=[],
            max_turns=RETRO_MAX_TURNS, timeout_s=min(RETRO_TIMEOUT_S, r.limits.agent_timeout_s),
            max_budget_usd=RETRO_BUDGET_USD, output_schema=_retro_schema(), ticket=r.ticket, effort="low",
        )
        try:
            result: AgentResult = await env.ports.agents.run(req, writer.sink)
        finally:
            writer.close()
        r.cost_usd += result.cost_usd
        r.tokens.input += result.tokens.input
        r.tokens.output += result.tokens.output
        r.tokens.cache_read += result.tokens.cache_read
        r.tokens.cache_write += result.tokens.cache_write
        r.retro.cost_usd = result.cost_usd
        if result.status != "ok":
            raise RuntimeError(result.error or f"The retro agent ended with status {result.status}")
        parsed = parse_retro(result.structured)
        if parsed is None:
            raise RuntimeError("The retro returned no valid structured result")
        learnings = parsed.learnings[:MAX_LEARNINGS]
        write_run_digest(executor, learnings, redactor)
        digested = True
        ids: list[str] = []
        redactor.write_text(
            retro_dir / OUTPUT_MD,
            (result.text.strip() + "\n\n" if result.text.strip() else "")
            + "\n".join(f"- {d.title} ({d.destination})" for d in learnings) + "\n",
        )
        r.retro.status, r.retro.items = "succeeded", ids
    except asyncio.CancelledError:
        r.retro.status, r.retro.error = "failed", "Interrupted before it finished"
        if not digested:  # shutting down: keep the digest, but don't start the librarian now
            write_run_digest(executor, [], redactor, wake=False)
        raise
    except Exception as exc:  # noqa: BLE001 - a retro never fails the run
        log.warning("retro of run %s/%s failed: %s", r.ticket, r.seq, exc)
        r.retro.status, r.retro.error = "failed", str(exc) or type(exc).__name__
        if not digested:
            write_run_digest(executor, [], redactor)
    finally:
        if r.retro is not None:
            r.retro.finished_at = utc_now_iso()
        try:
            _persist(executor)
            env.bus.knowledge()
        except Exception:  # noqa: BLE001
            log.exception("could not save the retro of run %s/%s", r.ticket, r.seq)


def schedule(executor: RunExecutor) -> asyncio.Task[None] | None:
    """Start the retro in a background task tied to the runtime (not the run task). Sets `record.retro` to running,
    then succeeded/failed/skipped, adds the cost to the run, saves, creates knowledge items, `bus.knowledge()`."""
    r = executor.record
    if r.kind not in ("issue", "feedback") or r.status not in ("succeeded", "failed") or r.retro is not None:
        return None
    if not load_settings(executor.env.project, apply_env=False).learn_from_runs:
        r.retro = RetroRecord(status="skipped", finished_at=utc_now_iso())
        _persist(executor)
        return None
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:  # no loop: nothing to schedule on
        return None
    r.retro = RetroRecord(status="running")
    _persist(executor)
    task = loop.create_task(run_retro(executor), name=f"retro-{r.ticket}-{r.seq}")
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    owner = getattr(executor.env, "background", None)
    if owner is not None:  # the runtime's set: `Runtime.stop` cancels the retro (recorded as failed, "Interrupted")
        owner.add(task)
        task.add_done_callback(owner.discard)
    return task


async def wait_idle() -> None:
    """Wait for every scheduled retro (tests, shutdown)."""
    while _tasks:
        await asyncio.gather(*list(_tasks), return_exceptions=True)
