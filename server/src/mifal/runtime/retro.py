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

from .states import is_succeeded_or_failed
from .. import brain, brain_index, claude_md, ticket_questions
from ..schemas import PlannerOutput, RetroLearning, RetroOutput, RetroRecord, RunRecord
from ..settings import load_settings
from ..util import utc_now_iso
from . import brain_usage, learning_gate, learning_route, librarian, roles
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
#: the retro sees every note title of the repo up to this many; above it the nearest to the run are kept
MAX_KNOWN_TITLES = 150
_WORD_RE = re.compile(r"[a-z0-9]{3,}")
_LEARNINGS_RE = re.compile(r"^#{1,6}\s*Learnings\s*$", re.IGNORECASE | re.MULTILINE)
_NEXT_HEADING_RE = re.compile(r"^#{1,6}\s", re.MULTILINE)

#: strong references to the running retro tasks (an asyncio task is otherwise only weakly held)
_tasks: set[asyncio.Task[None]] = set()

SYSTEM_PROMPT = (
    "You are the retro of a software factory. You read the log of one finished run and propose a few reusable "
    "facts about WORKING IN THIS REPOSITORY that a future agent would want to know before starting.\n\n"
    "Rules:\n"
    "- Reusable, repo-level facts only. Never task details, never what the issue was about, never code you would write.\n"
    "- Every learning has a `kind`. Ask yourself for the first three first:\n"
    "  - `decision`: a choice and its reason (\"events go through the bus, not direct calls, so the UI refreshes\").\n"
    "  - `convention`: a rule the code follows (\"every schema is exported from schemas/__init__.py\").\n"
    "  - `architecture`: how parts fit together (\"the runner calls the executor, which writes the run record\").\n"
    "  - `environment`: how the machine, a tool or the sandbox must be set up (\"run pytest with MIFAL_BIND_HOST unset\"). "
    "Only when it will matter again.\n"
    "  - `flaky-test`: a test that fails at random and how (\"test_parallel_reviewers_overlap fails under load\").\n"
    "  - `test-howto`: how to set up one test, fixture or fake. Only when it is not obvious from the neighbouring tests.\n"
    "- Do not propose: how long a test or command takes (it changes with the machine), a flaky test the registry "
    "already tracks, or an error that ruff, mypy or the compiler already explains "
    "in its own output.\n"
    "- At most 5 learnings; zero is a fine answer. Skip anything in the list of already known titles.\n"
    "- Each learning has a short title, a body in Markdown (a few lines), and a destination: `memory` for anything "
    "private (hosts, deploy steps, personal config, the existence of secrets), `claude_md` otherwise.\n"
    "- Never include secret values, tokens or passwords.\n"
    "- Every learning has a `trigger`: `failure` (a check step of this run failed: only then), `repair` (a Repair step "
    "ran), `answer` (a person answered a question or a review) or `observation` (none of these). An error the Coder hit "
    "while writing its own code or tests is an `observation`, not a `failure`. A `failure` or `repair` needs an "
    "evidence item that points at the failed check or the Repair step.\n"
    "- Every learning has 1 to 3 `evidence` items, each one of: `path:line` in the repo, `` `command` → result `` "
    "of a command the run ran, or an id of this run (`tr:<id>` trace entry, `ev:<id>` event, or a step id such as "
    "`04-coder` from the Steps list). At least one item must be a `path:line` or a command with its result: a step id "
    "or a trace id alone is dropped. The runtime checks each item; a learning whose evidence is not found is "
    "dropped. A fact without evidence is not a learning: leave it out.\n"
    "- When an `observation` restates one of the open candidates listed in the brief, set `same_as` to that "
    "candidate's id instead of proposing it as new.\n"
    f"- {roles.STRUCTURED_RULE}\n"
    "Reply with the structured result only."
)


def wants_retro(record: RunRecord, learn_from_runs: bool) -> bool:
    """issue/feedback run, status succeeded|failed, learn_from_runs."""
    return learn_from_runs and record.kind in ("issue", "feedback") and is_succeeded_or_failed(record.status)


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
        steps.append(f"- [{s.id}] {s.node_name} ({s.node_type}): {s.status}{' - ' + summary if summary else ''}")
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


def _answer_lines(record: RunRecord) -> list[str]:
    """What reviewers said and what people answered: review summaries, question answers, review notes."""
    out: list[str] = []
    for s in sorted(record.steps, key=lambda s: s.index):
        if s.node_type == "reviewer" and s.summary:
            out.append(f"- [{s.id}] {s.node_name}: {' '.join(s.summary.split())[:_CAP_SUMMARY]}")
        rv = s.review
        if rv is None or rv.answered_at is None:
            continue
        who = rv.answered_by or ("the manager" if rv.answer_source == "manager" else "mifal (autonomous umbrella)" if rv.answer_source == "autonomous" else "a person")
        for q, a in zip(rv.questions, rv.answers, strict=False):
            if a.strip():
                out.append(f"- [{s.id}] {who} answered \"{' '.join(q.split())[:300]}\": {' '.join(a.split())[:500]}")
        if rv.note.strip():
            out.append(f"- [{s.id}] {who} wrote: {' '.join(rv.note.split())[:500]}")
    return out


def _decision_lines(record: RunRecord, run_dir: Path) -> list[str]:
    """How each decision of the latest plan was made (issue #1128), in the words of the run page."""
    planners = [s for s in record.steps if s.role == "planner" and s.node_type == "agent" and s.status == "succeeded" and s.files.planner]
    if not planners:
        return []
    last = max(planners, key=lambda s: s.index)
    try:
        plan = PlannerOutput.model_validate_json((run_dir / "steps" / last.id / (last.files.planner or "planner.json")).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [f"- decision {' '.join(d.title.split())[:200]}: {ticket_questions.describe(d)}" for d in plan.decisions if ticket_questions.describe(d)]


def _words(text: str) -> set[str]:
    return set(_WORD_RE.findall(text.lower()))


def _run_text(record: RunRecord) -> str:
    """The words that say what the run was about: the issue title, the steps and what they said (summaries mention
    the files they touched), and the files the run changed (the diff risk's file list)."""
    parts = [record.issue.title if record.issue else ""]
    for s in record.steps:
        parts += [s.node_name, s.summary]
    if record.risk_diff is not None:
        parts += [f.path for f in record.risk_diff.files]
    return " ".join(parts)


def rank_titles(titles: list[str], run_text: str, limit: int = MAX_KNOWN_TITLES) -> list[str]:
    """All the titles when there are at most `limit`; otherwise the `limit` nearest to the run (most words shared
    with `run_text`), ties in the original order, shown in the original order."""
    if len(titles) <= limit:
        return list(titles)
    run_words = _words(run_text)
    scored = sorted(range(len(titles)), key=lambda i: (-len(_words(titles[i]) & run_words), i))
    return [titles[i] for i in sorted(scored[:limit])]


def build_retro_brief(
    record: RunRecord, run_dir: Path, existing_titles: list[str], candidates: list[dict[str, Any]] | None = None,
    refusals: list[str] | None = None, rates: str = "",
) -> Brief:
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
    answers = [*_answer_lines(record), *_decision_lines(record, run_dir)]
    if answers:
        parts.append("## Review and question answers\n" + "\n".join(answers))
    if candidates:
        parts.append(
            "## Open candidates (id: title)\nObservations seen once. If this run saw the same fact again, propose it "
            "as an `observation` with `same_as` set to the id.\n"
            + "\n".join(f"- {c['id']}: {str(c.get('title', ''))[:_CAP_TITLES]}" for c in candidates[:40])
        )
    if rates:
        parts.append("## Which kinds of learnings got confirmed\n" + rates)
    if refusals:
        parts.append(
            "## The owner did not want these (do not propose them again)\n" + "\n".join(f"- {r[:_CAP_TITLES]}" for r in refusals[:10])
        )
    shown = rank_titles(existing_titles, _run_text(record))
    titles = [f"- {t[:_CAP_TITLES]}" for t in shown]
    cut = f" ({len(shown)} of {len(existing_titles)} shown, the nearest to this run)" if len(shown) < len(existing_titles) else ""
    parts.append(f"## Already known titles (do not repeat){cut}\n" + ("\n".join(titles) or "(none)"))
    parts.append("Propose the learnings now.")
    return Brief(system_prompt=SYSTEM_PROMPT, prompt="\n\n".join(parts))


def split_learnings(structured: dict[str, Any] | None) -> tuple[list[RetroLearning], list[str]]:
    """(the valid learnings, the titles of the invalid ones) of a structured retro result, at most MAX_LEARNINGS items.
    A learning without a trigger or evidence is invalid: it is not a learning."""
    items = structured.get("learnings") if isinstance(structured, dict) else None
    if not isinstance(items, list):
        return [], []
    valid: list[RetroLearning] = []
    invalid: list[str] = []
    for item in items[:MAX_LEARNINGS]:
        try:
            valid.append(RetroLearning.model_validate(item))
        except ValidationError:
            title = item.get("title") if isinstance(item, dict) else None
            invalid.append(title if isinstance(title, str) and title.strip() else "(untitled)")
    return valid, invalid


def parse_retro(structured: dict[str, Any] | None) -> RetroOutput | None:
    """The retro's result. A list too long is cut to the first MAX_LEARNINGS; a learning that is invalid (no
    evidence) is left out (`_gate` counts it as dropped); None when the result has no list."""
    if not isinstance(structured, dict) or not isinstance(structured.get("learnings"), list):
        return None
    return RetroOutput(learnings=split_learnings(structured)[0])


def _retro_schema() -> dict[str, Any]:
    ready = getattr(roles, "RETRO_SCHEMA", None)
    return ready if isinstance(ready, dict) else roles._schema_of(RetroOutput)  # noqa: SLF001


def brain_use(trace: Path, vault: Path | None) -> tuple[int, int, list[str]]:
    """(vault reads, brain searches, notes read) of one step trace. A search is a Bash command that runs
    `mifal brain search`; words of it inside an Edit or a grep are not one (`brain_usage.is_search`). Vault reads are
    the tool calls whose input mentions the vault path. A missing or unreadable trace counts as no use."""
    forms = {str(vault), str(vault.resolve())} if vault is not None else set()
    entries = brain_usage.trace_entries(trace)
    reads = 0
    notes: list[str] = []
    for e in entries:
        if brain_usage.is_search(e):
            continue
        text = json.dumps(e["input"], ensure_ascii=False)
        if any(f in text for f in forms):
            reads += 1
    if vault is not None:
        notes = [f"{n}.md" for n in brain_usage.opened_notes(entries, vault)]
    return reads, brain_usage.count_searches(entries), notes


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


def _dropped_line(gated: learning_gate.Gated, title: str) -> str:
    """Why a learning was dropped: the evidence items that failed and the reason of each."""
    why = gated.dropped_why.get(title)
    if not why:
        return "dropped: no evidence given"
    if why[0].reason in learning_route.REASONS:  # it went elsewhere: the reason says where
        return f"dropped: {learning_route.REASONS[why[0].reason]}"
    return "dropped: evidence not found: " + "; ".join(r.describe() for r in why)


def _dropped_listing(gated: learning_gate.Gated, title: str) -> str:
    why = gated.dropped_why.get(title)
    if not why:
        return f"\n- dropped: no evidence given: {title}"
    if why[0].reason in learning_route.REASONS:
        return f"\n- dropped: {learning_route.REASONS[why[0].reason]}: {title}"
    return f"\n- dropped: evidence not found: {title} ({'; '.join(r.describe() for r in why)})"


_HOW_LINES = {
    "kind_bar": " Qualified by the kind of learning (a decision, convention or architecture needs no second run).",
    "new_bar": " Qualified by the new bar (an open candidate of a kind that needs no second run).",
}


def _how_line(how: str) -> str:
    if not how:
        return ""
    return _HOW_LINES.get(how) or f" Confirmed by: {how.replace('_', ' ')}."


def _gated_parts(gated: learning_gate.Gated) -> list[str]:
    """The digest sections of a gated retro: what qualified (with trigger, evidence and run count), what was dropped,
    what waits as a candidate and what expired (the librarian lists the expired ones in log.md)."""
    parts: list[str] = []
    if gated.qualified:
        parts.append("## Proposed learnings\n" + "\n\n".join(
            f"### {q.learning.title} ({q.learning.destination})\n"
            f"Kind: {q.kind or q.learning.kind}. Trigger: {q.trigger}. Seen in {q.runs} run{'s' if q.runs != 1 else ''}."
            f"{_how_line(q.how)}\n"
            f"{'Scope: machine (repos: ' + ', '.join(q.repos) + '). File it under topics/ with `repos:`.' + chr(10) if q.scope == 'machine' else ''}"
            f"Evidence: {'; '.join(q.evidence)}\n\n{q.learning.body_md}" for q in gated.qualified))
    if gated.matched:
        parts.append("## Matched\n" + "\n".join(f"- {t} - matched {m} (restated)" for t, m in gated.matched))
    if gated.dropped:
        parts.append("## Dropped learnings\n" + "\n".join(f"- {t} - {_dropped_line(gated, t)}" for t in gated.dropped))
    if gated.waiting:
        parts.append("## Candidates waiting\n" + "\n".join(
            f"- {t} - waiting for a second run (not a note yet)" for t in gated.waiting))
    if gated.expired:
        parts.append("## Candidates expired\n" + "\n".join(
            f"- {c.get('title', '')} - expired: not confirmed within {learning_gate.EXPIRE_DAYS} days and {learning_gate.EXPIRE_RUNS} runs" for c in gated.expired))
    return parts


def run_digest(
    record: RunRecord, run_dir: Path, learnings: list[Any], vault: Path | None = None,
    gated: learning_gate.Gated | None = None, brain_use_lines: list[str] | None = None,
) -> str:
    """The raw digest of a run (docs/brain.md §3): steps, check failures, repairs, review summaries, learnings.
    With `gated` (toggle `mifal-153-brain-evidence`) only the learnings that cleared the bar are listed, each with
    its trigger, evidence and run count."""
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
    use = brain_use_lines if brain_use_lines is not None else _brain_use_lines(record, run_dir, vault)
    if use:
        parts.append("## Brain use\n" + "\n".join(use))
    depth = _review_depth_lines(record)
    if depth:
        parts.append("## Review depth\n" + "\n".join(depth))
    if gated is not None:
        parts.extend(_gated_parts(gated))
    elif learnings:
        parts.append("## Proposed learnings\n" + "\n\n".join(
            f"### {d.title} ({d.destination})\n{d.body_md}" for d in learnings))
    return "\n\n".join(parts)


def origin_tickets(ticket: int, gated: learning_gate.Gated | None) -> list[int]:
    """Whose text a digest holds (the judge's provenance, docs/brain.md §3): this ticket and the tickets of the earlier
    runs behind a learning that a second run confirmed."""
    found = [int(ticket)]
    for q in gated.qualified if gated is not None else []:
        for key in q.run_keys:
            head = str(key).split("/", 1)[0]
            if head.isdigit() and int(head) not in found:
                found.append(int(head))
    return found


def origin_authors(executor: RunExecutor) -> list[str]:
    """Whose comments and reviews the run read (the judge's provenance): the authors of the issue's comments as the run
    saw them, and the reviewer of the pull request feedback it worked from. Sorted, without repeats; the judge holds a note
    that rests on an author who is not the owner or a trusted one."""
    found: set[str] = set()
    issue = getattr(executor, "_issue", None)
    for c in getattr(issue, "comments", None) or []:
        found.add(str(c.author or "unknown"))
    fb = executor.record.feedback
    if fb is not None and fb.kind == "review" and fb.reviewer:
        found.add(fb.reviewer)
    return sorted(found)


def _write_digest_file(
    executor: RunExecutor, learnings: list[Any], redactor: Redactor,
    gated: learning_gate.Gated | None, brain_use_lines: list[str] | None,
) -> str | None:
    """The disk part of the digest (reads the run, writes the vault; touches no loop object). Returns the repo name
    (or "") when written, None when it failed. Never raises."""
    r = executor.record
    try:
        repo = librarian.repo_name(executor.env)
        vault = librarian.vault_of(executor.env)
        body = run_digest(r, executor.paths.run_dir(r.ticket, r.seq), learnings, vault.path, gated, brain_use_lines)
        vault.write_raw(
            "run", f"{r.ticket} {r.issue.title if r.issue else r.kind}", body, repo=repo, redactor=redactor,
            stem=f"{(r.finished_at or utc_now_iso())[:10]}-{brain.repo_slug(repo or 'repo')}-{r.ticket}-{r.seq}",
            extra={"origin_tickets": origin_tickets(r.ticket, gated), "origin_authors": origin_authors(executor)},
        )
        return repo or ""
    except Exception:  # noqa: BLE001 - the brain never fails the retro
        log.exception("could not write the raw digest of run %s/%s", r.ticket, r.seq)
        return None


def _digest_done(executor: RunExecutor, repo: str | None, wake: bool) -> None:
    """The loop part: tell the bus and wake the librarian (`schedule` needs the running loop)."""
    if repo is None:
        return
    r, env = executor.record, executor.env
    try:
        env.bus.brain()
        if wake:
            librarian.schedule(env, repo or None)
    except Exception:  # noqa: BLE001 - the brain never fails the retro
        log.exception("could not announce the raw digest of run %s/%s", r.ticket, r.seq)


def write_run_digest(
    executor: RunExecutor, learnings: list[Any], redactor: Redactor, *, wake: bool = True,
    gated: learning_gate.Gated | None = None, brain_use_lines: list[str] | None = None,
) -> None:
    """Write the run's raw digest into the brain (redacted) and, with `wake`, wake the librarian. Never raises."""
    _digest_done(executor, _write_digest_file(executor, learnings, redactor, gated, brain_use_lines), wake)


async def awrite_run_digest(
    executor: RunExecutor, learnings: list[Any], redactor: Redactor, *, wake: bool = True,
    gated: learning_gate.Gated | None = None, brain_use_lines: list[str] | None = None,
) -> None:
    """#1275: `write_run_digest` with the disk work (`run_digest`, `vault.write_raw`, so `render_index`) off the event
    loop. The bus and the librarian's task stay on the loop. Never raises (but passes a cancel)."""
    repo = await asyncio.to_thread(_write_digest_file, executor, learnings, redactor, gated, brain_use_lines)
    _digest_done(executor, repo, wake)


def _persist(executor: RunExecutor) -> None:
    """Save the retro without touching the GitHub status comment (the run is already finished).

    The run finished before the retro, so others may have saved the record since: sync records a PR merged by hand,
    the merge stage stores the rebased `verified_sha`. The executor's copy (the retro's working copy) does not have
    those, so only what the retro owns (`retro`, `cost_usd`, `tokens`) goes onto the record as it is on disk now;
    saving the old copy would undo them."""
    r = executor.record
    try:
        current = executor.env.index.load(r.ticket, r.seq)
    except FileNotFoundError:  # the run was deleted (a closed task): saving it would bring the task back
        log.info("retro: run %s/%s is gone, not saving it", r.ticket, r.seq)
        return
    except (OSError, ValueError) as exc:  # unreadable: the executor's copy is the best there is
        log.warning("retro: could not reload run %s/%s, saving its own copy: %s", r.ticket, r.seq, exc)
        current = r
    else:
        current.retro, current.cost_usd, current.tokens = r.retro, r.cost_usd, r.tokens
    save_record(executor.paths, current)
    executor.env.index.upsert(current)
    executor.env.bus.run(current.ticket, current.seq)


def _open_candidates(vault: brain.Vault, repo: str) -> list[dict[str, Any]]:
    try:
        return learning_gate.open_candidates(vault, repo)
    except Exception:  # noqa: BLE001 - the candidate list is a hint; the retro runs without it
        log.exception("could not read the brain's candidates")
        return []


def _rates_line(vault: brain.Vault, repo: str) -> str:
    try:
        return learning_gate.rates_line(vault, repo)
    except Exception:  # noqa: BLE001 - a hint; the retro runs without it
        log.exception("could not read the learning rates")
        return ""


def _gate(
    executor: RunExecutor, vault: brain.Vault, repo: str, structured: dict[str, Any] | None,
    learnings: list[RetroLearning],
) -> learning_gate.Gated | None:
    """Check the evidence and apply the bar (docs/brain.md §3). A learning the agent sent without evidence counts as
    proposed and dropped. A failure of the gate itself leaves the digest without learnings: nothing unchecked reaches
    the librarian."""
    r = executor.record
    try:
        vault.ensure()
        gated = learning_gate.gate(
            vault, repo, learnings, learning_gate.run_evidence(executor.paths, r),
            redactor=getattr(executor, "redactor", None) or default_redactor(),
            engine=getattr(executor.env, "engine", None),
        )
        for title in split_learnings(structured)[1]:
            learning_gate.log_event(vault, "proposed", repo, title)
            learning_gate.log_event(vault, "dropped", repo, title, reasons=["no_evidence"])
            gated.dropped.append(title)  # no `dropped_why`: the digest says "no evidence given"
        return gated
    except Exception:  # noqa: BLE001 - the brain never fails the retro
        log.exception("could not apply the learning bar for run %s/%s", r.ticket, r.seq)
        return learning_gate.Gated()


def existing_titles(env: Any, vault: brain.Vault, repo: str | None) -> list[str]:
    """Titles the retro must not repeat: the repo's brain notes and the CLAUDE.md headings of the main checkout."""
    titles: list[str] = []
    if repo and (vault.path / ".git").exists():
        try:
            titles += [n.title for n in brain_index.list_notes(vault, repo)]
        except Exception:  # noqa: BLE001 - the list is a hint; the retro runs without it
            log.exception("could not list the brain notes of %s", repo)
    titles += claude_md.claude_md_titles(claude_md.read_claude_md(env.project.root))
    return list(dict.fromkeys(titles))


_TRANSIENT_RE = re.compile(r"timed? ?out|timeout|rate.?limit|overloaded|connection (?:reset|refused|error|closed|aborted)|temporarily|try again|\b529\b|\b50[23]\b", re.IGNORECASE)
#: how long the automatic retry of a transient retro failure waits (tests set it to 0)
RETRO_RETRY_DELAY_S = 20.0


def is_transient(error: str) -> bool:
    """A retro error that a second try may get past: a timeout, a rate limit or an overloaded service, a dropped
    connection."""
    return bool(_TRANSIENT_RE.search(error))


def evidence_feedback(failed: dict[str, list[learning_gate.EvidenceResult]], learnings: list[Any]) -> str:
    """The retry's extra section: each learning whose evidence did not check out, with each item and why."""
    lines = ["## Your evidence failed", "The runtime checked every evidence item of your learnings and none of them held. "
             "Correct the evidence (a `path:line` that exists, a command the run really ran) or drop the learning. "
             "Reply with the full list again."]
    for lr in learnings:
        lines.append(f"- {lr.title}")
        for res in failed.get(lr.title, []):
            lines.append(f"  - {res.item}: {learning_gate.REASONS.get(res.reason, res.reason)}")
    return "\n".join(lines)


async def _ask(
    executor: RunExecutor, step_dir: Path, redactor: Redactor, brief: Brief, budget: float,
) -> AgentResult:
    """One retro agent call: the prompt and the trace go to `step_dir`; cost and tokens are added to the run."""
    r, env = executor.record, executor.env
    step_dir.mkdir(parents=True, exist_ok=True)
    redactor.write_text(step_dir / PROMPT_MD, brief.system_prompt + "\n\n---\n\n" + brief.prompt)
    writer = TraceWriter(step_dir, redactor)
    req = AgentRequest(
        step_dir=step_dir, cwd=step_dir, role="retro", agent_file=None, node_name="Retro",
        system_prompt=brief.system_prompt, prompt=brief.prompt, model=env.settings.default_model, tools=[],
        max_turns=RETRO_MAX_TURNS, timeout_s=min(RETRO_TIMEOUT_S, r.limits.agent_timeout_s),
        max_budget_usd=budget, output_schema=_retro_schema(), ticket=r.ticket, effort="low",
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
    if r.retro is not None:
        r.retro.cost_usd += result.cost_usd
    return result


def _gate_failed(learnings: list[Any], run: learning_gate.RunEvidence) -> dict[str, list[learning_gate.EvidenceResult]] | None:
    """When every learning of a non-empty list has evidence that does not hold: why, per title. None otherwise."""
    if not learnings:
        return None
    why: dict[str, list[learning_gate.EvidenceResult]] = {}
    for lr in learnings:
        verdict = learning_gate.evaluate(lr, run)
        if verdict.supported:
            return None
        why[lr.title] = verdict.failures()
    return why


async def _retro_body(executor: RunExecutor, state: dict[str, bool]) -> None:
    """One attempt at the retro: ask the agent (once more with the reasons when every evidence failed), gate, digest."""
    r, env = executor.record, executor.env
    paths: RuntimePaths = executor.paths
    retro_dir = paths.run_dir(r.ticket, r.seq) / RETRO_DIR
    redactor: Redactor = getattr(executor, "redactor", None) or default_redactor()
    retro_dir.mkdir(parents=True, exist_ok=True)
    gating = learning_gate.enabled(env.project.home)  # toggle mifal-153-brain-evidence
    vault = librarian.vault_of(env)
    repo = librarian.repo_name(env)
    candidates = _open_candidates(vault, repo) if gating and repo else []
    refusals = vault.recent_refusals(repo) if repo else []
    brief = build_retro_brief(
        r, paths.run_dir(r.ticket, r.seq), existing_titles(env, vault, repo), candidates, refusals,
        _rates_line(vault, repo) if gating and repo else "",
    )
    result = await _ask(executor, retro_dir, redactor, brief, RETRO_BUDGET_USD)
    if result.status != "ok":
        raise RuntimeError(result.error or f"The retro agent ended with status {result.status}")
    parsed = parse_retro(result.structured)
    if parsed is None:
        raise RuntimeError("The retro returned no valid structured result")
    learnings = parsed.learnings[:MAX_LEARNINGS]
    if gating and repo:
        why = _gate_failed(learnings, learning_gate.run_evidence(paths, r))
        left = RETRO_BUDGET_USD - result.cost_usd
        if why is not None and left > 0:  # one chance to correct the evidence, within the same budget
            retry_brief = Brief(
                system_prompt=brief.system_prompt, prompt=brief.prompt + "\n\n" + evidence_feedback(why, learnings),
            )
            try:
                second = await _ask(executor, retro_dir / "retry", redactor, retry_brief, left)
            except Exception as exc:  # noqa: BLE001 - a failed second try keeps the first answer (CancelledError passes)
                log.warning("the retro's evidence retry failed, keeping the first answer: %s", exc)
                second = None
            again = parse_retro(second.structured) if second is not None and second.status == "ok" else None
            if again is not None:
                result, learnings = second, again.learnings[:MAX_LEARNINGS]
    # #1275: the vault's files and the evidence read the disk: off the event loop, in the same order as before
    gated = await asyncio.to_thread(_gate, executor, vault, repo, result.structured, learnings) if gating and repo else None
    try:
        use = await asyncio.to_thread(_brain_use_lines, r, paths.run_dir(r.ticket, r.seq), vault.path)
    except Exception:  # noqa: BLE001 - the digest reads it again and reports a failure itself
        use = None
    await awrite_run_digest(executor, learnings, redactor, gated=gated, brain_use_lines=use)
    state["digested"] = True
    listing = (
        "\n".join(f"- {q.learning.title} ({q.learning.destination}, {q.trigger}, {q.runs} run(s))" for q in gated.qualified)
        + "".join(_dropped_listing(gated, t) for t in gated.dropped)
        + "".join(f"\n- waiting as a candidate: {t}" for t in gated.waiting)
        if gated is not None else "\n".join(f"- {d.title} ({d.destination})" for d in learnings)
    )
    redactor.write_text(
        retro_dir / OUTPUT_MD, (result.text.strip() + "\n\n" if result.text.strip() else "") + listing + "\n",
    )
    assert r.retro is not None
    r.retro.status, r.retro.items, r.retro.error, r.retro.error_kind = "succeeded", [], None, None


async def run_retro(executor: RunExecutor) -> None:
    """The retro of a finished run (awaitable; `schedule` runs it in the background). A transient failure (timeout,
    rate limit, connection) is retried once after `RETRO_RETRY_DELAY_S`."""
    r, env = executor.record, executor.env
    redactor: Redactor = getattr(executor, "redactor", None) or default_redactor()
    if r.retro is None or r.retro.status != "running":
        r.retro = RetroRecord(status="running")
        _persist(executor)
    # the digest is built from the run record, so every finished run gets one; only its learnings need the agent
    state = {"digested": False}
    try:
        try:
            await _retro_body(executor, state)
        except Exception as exc:  # noqa: BLE001
            if state["digested"] or not is_transient(str(exc) or type(exc).__name__) or r.retro.attempts >= 2:
                raise
            log.info("retro of run %s/%s failed with a transient error, retrying once: %s", r.ticket, r.seq, exc)
            r.retro.attempts = 2
            await asyncio.sleep(RETRO_RETRY_DELAY_S)
            await _retro_body(executor, state)
    except asyncio.CancelledError:
        r.retro.status, r.retro.error = "failed", "Interrupted before it finished"
        if not state["digested"]:  # shutting down: keep the digest, but don't start the librarian now
            write_run_digest(executor, [], redactor, wake=False)  # cancelled: stays sync, a to_thread would be cancelled
        raise
    except Exception as exc:  # noqa: BLE001 - a retro never fails the run
        log.warning("retro of run %s/%s failed: %s", r.ticket, r.seq, exc)
        r.retro.status, r.retro.error = "failed", str(exc) or type(exc).__name__
        r.retro.error_kind = "transient" if is_transient(r.retro.error) else "other"
        if not state["digested"]:
            await awrite_run_digest(executor, [], redactor)
    finally:
        if r.retro is not None:
            r.retro.finished_at = utc_now_iso()
        try:
            _persist(executor)
            env.bus.knowledge()
        except Exception:  # noqa: BLE001
            log.exception("could not save the retro of run %s/%s", r.ticket, r.seq)


def reset_failed(executor: RunExecutor) -> bool:
    """Clear a failed retro so `schedule` runs it again. False when the retro did not fail."""
    r = executor.record
    if r.retro is None or r.retro.status != "failed":
        return False
    r.retro = None
    return True


def schedule(executor: RunExecutor) -> asyncio.Task[None] | None:
    """Start the retro in a background task tied to the runtime (not the run task). Sets `record.retro` to running,
    then succeeded/failed/skipped, adds the cost to the run, saves, creates knowledge items, `bus.knowledge()`."""
    r = executor.record
    if r.kind not in ("issue", "feedback") or not is_succeeded_or_failed(r.status) or r.retro is not None:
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
    loop = asyncio.get_running_loop()
    # a task of another loop (a finished test or runtime) never completes here: forget it, do not wait for it
    for t in [t for t in _tasks if t.get_loop() is not loop]:
        _tasks.discard(t)
    while pending := [t for t in _tasks if not t.done()]:
        await asyncio.gather(*pending, return_exceptions=True)
