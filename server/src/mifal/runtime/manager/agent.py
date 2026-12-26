"""The board manager's agent: one analysis with options for every open problem (docs/manager.md).

Sonnet decides first. Opus decides on the same brief when Sonnet is unsure (`confidence < 0.6` or `escalate`), or when
the owner already applied a choice for this cause and it did not resolve it. A per-repo daily budget stops new calls.
The agent itself changes nothing: the owner applies an option (`apply.py`), or the manager applies its recommendation
when that action is `auto` and the safety rules allow it (`auto.py`)."""

from __future__ import annotations

import hashlib
import json
import logging
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError
from sqlmodel import Session, select

from ...models import OPUS as _M_OPUS, SONNET as _M_SONNET
from ... import merge_hold
from ... import merge_manager as mm
from ...agents import load_agent_meta, strip_frontmatter
from ...db import IssueRow, ManagerEventRow, ManagerProblemRow
from ...schemas import ManagerDecision, TraceEntry
from ...settings import load_manager, manager_enabled
from .. import roles
from ..ports import AgentRequest, AgentResult
from ..redact import Redactor, default_redactor
from ..runindex import append_event
from . import actions, auto, causes, detect, facts, learn, ledger, levels, store, track
from .detect import HOLD_KINDS

if TYPE_CHECKING:
    from ..engine import Runtime

log = logging.getLogger("mifal.manager")

AGENT_FILE = "agent-manager.md"
SONNET = _M_SONNET
OPUS = _M_OPUS
CONFIDENCE_MIN = 0.6
#: how long an applied choice has to work before the manager looks at a problem that is still there
SETTLE = timedelta(minutes=10)
#: how long a problem whose decision failed (invalid output, agent error) is left alone
FAIL_BACKOFF = timedelta(hours=1)
#: the longest a `wait` action may ask the manager to leave a problem alone
WAIT_MAX_MIN = 180
MAX_TURNS = 12
TIMEOUT_S = 300
CALL_BUDGET_USD = 1.0
#: size limits of the parts of the brief (characters)
CUT_BODY, CUT_OUTPUT, CUT_LINE, MAX_STEPS, MAX_CARDS, MAX_HISTORY = 2000, 3500, 300, 15, 15, 8

_OUTPUT_FILES = ("stderr", "stdout", "output")


def output_schema() -> dict[str, Any]:
    return roles._schema_of(ManagerDecision)  # noqa: SLF001


def parse_decision(structured: dict[str, Any] | None) -> ManagerDecision:
    """The validated decision. Raises ValueError (with the reason) for anything else."""
    if not isinstance(structured, dict):
        raise ValueError("The manager returned no structured result")
    try:
        return ManagerDecision.model_validate(structured)
    except ValidationError as exc:
        first = exc.errors()[0] if exc.errors() else {}
        where = ".".join(str(p) for p in first.get("loc", ()))
        raise ValueError(f"Invalid decision ({where}): {first.get('msg', 'does not match the schema')}") from exc


# ---- time ----------------------------------------------------------------------------------------


def _utc(now: datetime) -> datetime:
    return now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)


def day_of(now: datetime) -> str:
    return _utc(now).astimezone(timezone.utc).date().isoformat()


def _at(row: ManagerEventRow) -> datetime | None:
    try:
        return _utc(datetime.fromisoformat(row.at))
    except ValueError:
        return None


# ---- the budget ----------------------------------------------------------------------------------


def spent_today(rt: Runtime, now: datetime) -> float:
    """What today's agent calls cost (UTC day), valid or not."""
    day = day_of(now)
    return sum(
        float(store.data_of(e).get("cost_usd") or 0.0)
        for e in store.events_of(rt.engine, kinds=["decision"]) if e.at.startswith(day)
    )


def cap_usd(rt: Runtime) -> float:
    return load_manager(rt.project).daily_cap_usd


def over_budget(rt: Runtime, now: datetime) -> bool:
    return spent_today(rt, now) >= cap_usd(rt)


def _note_cap(rt: Runtime, row: ManagerProblemRow, now: datetime) -> None:
    """Say once per day and problem that the budget is used up."""
    day = day_of(now)
    for e in store.events_of(rt.engine, problem_key=row.key, kinds=["error"]):
        if store.data_of(e).get("capped_on") == day:
            return
    store.add_event(
        rt.engine, "error", "Manager budget reached today", at=now, problem_key=row.key, ticket=row.ticket,
        link=row.link, data={"capped_on": day, "cap_usd": cap_usd(rt)},
    )


# ---- the brief -----------------------------------------------------------------------------------


def _cut(text: str, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _tail(text: str, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else "…" + text[-(limit - 1):].lstrip()


def _untrusted(text: str) -> str:
    return f"<untrusted>\n{text}\n</untrusted>" if text.strip() else "(none)"


def _step_tail(rt: Runtime, ticket: str, seq: int, step: Any) -> str:
    """The end of what the failing step wrote (its stderr, stdout or output)."""
    step_dir = rt.paths.step_dir(ticket, seq, step.id)
    parts: list[str] = []
    for field in _OUTPUT_FILES:
        name = getattr(step.files, field, None)
        if not name:
            continue
        try:
            text = (step_dir / name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if text.strip():
            parts.append(f"[{name}]\n{_tail(text, CUT_OUTPUT)}")
    return "\n\n".join(parts)


def _run_section(rt: Runtime, ticket: int) -> list[str]:
    try:
        record = rt.index.latest_for_issue(ticket)
    except Exception:  # noqa: BLE001 - the brief is a best effort
        log.exception("manager: could not read the latest run of #%s", ticket)
        record = None
    if record is None:
        return ["## The latest run", "", "The ticket has no run."]
    lines = [
        "## The latest run", "",
        f"Run {record.seq} ({record.kind}): {record.status}"
        + (f"; error {record.error.reason}: {_cut(record.error.message, CUT_LINE)}" if record.error else ""),
        "", "Steps (last first):",
    ]
    for st in list(reversed(record.steps))[:MAX_STEPS]:
        lines.append(f"- {st.id} {st.node_name} [{st.status}] {_cut(st.summary, 160)}".rstrip())
    failed = next((s for s in reversed(record.steps) if s.status == "failed"), None) or (
        record.steps[-1] if record.steps else None)
    if failed is not None:
        tail = _step_tail(rt, record.ticket, record.seq, failed)
        lines += ["", f"Output of {failed.node_name} ({failed.id}), its end:", _untrusted(tail)]
    return lines


def _facts_section(rt: Runtime, row: ManagerProblemRow) -> list[str]:
    """The facts the failure alone does not show (#473): what the step wrote and whether it still runs, what it waits
    for, the machine, the run's PR and CI, the branch. Each part only when it applies; each best effort."""
    if row.ticket is None:
        return []
    try:
        record = rt.index.latest_for_issue(row.ticket)
    except Exception:  # noqa: BLE001
        log.exception("manager: could not read the latest run of #%s", row.ticket)
        return []
    if record is None:
        return []
    now = rt.manager_clock()
    running = next((s for s in reversed(record.steps) if s.status == "running"), None)
    failed = next((s for s in reversed(record.steps) if s.status == "failed"), None)
    step = running or failed
    lines: list[str] = []
    if step is not None:
        lines += [f"Step {step.node_name} ({step.id}) [{step.status}]:"]
        if running is not None or not step.files.stdout:
            lines += facts.safe(lambda: facts.step_output_lines(rt, record, step), "step output")
        if running is not None:
            lines += facts.safe(lambda: facts.process_lines(rt, record, step), "process")
            lines += facts.safe(lambda: facts.wait_lines(rt, record, step, now), "wait")
        lines += facts.safe(lambda: facts.usual_lines(rt, record, step), "usual duration")
    if running is not None or row.kind == "stuck_step":
        lines += [""] + facts.safe(lambda: facts.machine_lines(rt), "machine")
    if record.pr is not None:
        lines += [""] + facts.safe(lambda: facts.pr_ci_lines(rt, record, step, rt.ports.github), "PR and CI")
    if record.branch:
        lines += [""] + facts.safe(lambda: facts.branch_lines(rt, record, rt.ports.git), "branch")
        if step is not None and rt.ports.git is not None:
            lines += facts.safe(lambda: _excerpts(rt, record, step), "file excerpts")
    return ["## Facts the failure does not show", "", *lines] if lines else []


def _excerpts(rt: Runtime, record: Any, step: Any) -> list[str]:
    """What the failing files say, read from the branch head: the paths the step's errors, its result and its log tail
    name (the manager's own tools read the main checkout, not this branch)."""
    texts: list[str] = list(facts._step_errors(rt, record, step))
    step_dir = rt.paths.step_dir(record.ticket, record.seq, step.id)
    for name in (facts.STDOUT_LOG, facts.STDERR_LOG):
        try:
            texts.append(facts._tail((step_dir / name).read_text(encoding="utf-8", errors="replace"), facts.CUT_LOG * 2))
        except OSError:
            continue
    found = facts.file_excerpt_lines(rt.ports.git, f"origin/{record.branch}", texts)
    if not found:
        return []
    return ["", "Files the failure names, read at the branch head (read them before you name a cause; they are in this brief, "
            "so do not say you have not opened the files):", *found]


def _ci_section(rt: Runtime, row: ManagerProblemRow, detail: dict[str, Any]) -> list[str]:
    stage = None
    if row.ticket is not None:
        try:
            stage = mm.stage_records(rt.engine).get(row.ticket)
        except Exception:  # noqa: BLE001
            log.exception("manager: could not read the merge stage of #%s", row.ticket)
    ci = (stage or {}).get("ci") if isinstance(stage, dict) else None
    if not ci and row.kind not in ("red_ci", "merge_failed"):
        return []
    lines = ["## CI", ""]
    if detail.get("failing"):
        lines.append("Failing checks: " + ", ".join(str(n) for n in detail["failing"]))
    if isinstance(ci, dict):
        run_url = ci.get("run_url") or ""
        lines += [
            f"Failed job: {ci.get('job') or 'unknown'}" + (f" ({run_url})" if run_url else ""),
            "Failed tests: " + (", ".join(map(str, ci.get("test_ids") or [])) or "none reported"),
            f"Triage so far: {ci.get('triage') or 'none'}",
            _untrusted(_cut(str(ci.get("excerpt") or ""), CUT_OUTPUT)),
        ]
    return lines


def _merge_section(rt: Runtime, row: ManagerProblemRow, detail: dict[str, Any]) -> list[str]:
    """A PR the merge manager holds or failed to merge: the stored outcome and the stage's own reason, so the decision
    never guesses a cause (#1186)."""
    if row.kind not in HOLD_KINDS or row.ticket is None:
        return []
    lines = ["## The merge", ""]
    try:
        outcome = mm.outcome_details(rt.engine).get(row.ticket) or {}
        stage = mm.stage_records(rt.engine).get(row.ticket) or {}
    except Exception:  # noqa: BLE001
        log.exception("manager: could not read the merge of #%s", row.ticket)
        outcome, stage = {}, {}
    lines.append(f"Merge outcome: {outcome.get('outcome') or 'none stored'}" + (f" - {outcome['detail']}" if outcome.get("detail") else ""))
    if stage:
        lines.append(f"Merge stage {stage.get('n')}: {stage.get('status')}"
                     + (f", category {stage['category']}" if stage.get("category") else "")
                     + (f" - {stage['summary']}" if stage.get("summary") else ""))
    hold = merge_hold.HoldFacts.from_dict(detail.get("hold"))
    if hold is not None:
        lines.append("Why it waits: " + merge_hold.text(hold, row.summary))
        if hold.replaced_by_run is not None:
            lines.append(f"Replaced: head {hold.old_head[:7]} is not in {hold.new_head[:7]}; run {hold.replaced_by_run} has "
                         f"{hold.reviews_approved} of {hold.reviews_total} reviews approved; CI passed on the new head: "
                         f"{'yes' if hold.ci_passed else 'no'}.")
        if hold.stacked:
            lines.append("Stacked behind it: " + ", ".join(f"#{n}" for n in hold.stacked))
    lines += ["", "Use the reason above. Do not guess a CI cause when it says the PR was replaced: a PR a run replaced waits "
              "for the owner's review and never merges by itself. Marking a PR reviewed is the owner's click, never yours."]
    return lines


def _board_section(rt: Runtime, row: ManagerProblemRow) -> list[str]:
    with Session(rt.engine) as s:
        issues = {i.number: i for i in s.exec(select(IssueRow).where(IssueRow.state == "open")).all()}
    mine = issues.get(row.ticket) if row.ticket is not None else None
    runs = detect._latest_runs(rt.engine)  # noqa: SLF001
    lines = ["## The board around the ticket", ""]
    shown = 0
    for number, issue in sorted(issues.items()):
        if number == row.ticket or (mine is not None and issue.workflow_id != mine.workflow_id):
            continue
        run = runs.get(number)
        lines.append(f"- #{number} {_cut(issue.title, 80)}: " + (f"run {run.seq} {run.status}" if run else "no run"))
        shown += 1
        if shown >= MAX_CARDS:
            lines.append("- ...")
            break
    return lines if shown else lines + ["No other open cards."]


def _history_section(rt: Runtime, row: ManagerProblemRow) -> list[str]:
    lines = ["## Earlier decisions on this ticket", ""]
    events = store.events_of(rt.engine, ticket=row.ticket, kinds=["decision", "owner_choice", "action"]) if row.ticket else []
    events = [e for e in events if store.data_of(e).get("valid", True)][-MAX_HISTORY:]
    for e in events:
        data = store.data_of(e)
        who = {"decision": f"{data.get('model', 'manager')} suggested", "action": "the manager did"}.get(e.kind, "the owner chose")
        lines.append(f"- {e.at[:16]} {who}: {_cut(e.text, CUT_LINE)}")
    return lines if events else lines + ["None."]


def _question_section(rt: Runtime, row: ManagerProblemRow) -> list[str]:
    """What a run that waits in a User review step asks: the questions and what they are about (#415)."""
    if row.ticket is None:
        return []
    try:
        record = rt.index.latest_for_issue(row.ticket)
    except Exception:  # noqa: BLE001 - the brief is a best effort
        log.exception("manager: could not read the waiting run of #%s", row.ticket)
        return []
    step = None
    if record is not None and record.status == "waiting":
        step = next((s for s in record.steps if s.status == "waiting" and s.review is not None), None)
    if step is None:
        return ["## The question", "", "The run no longer waits for an answer."]
    rv = step.review
    lines = ["## The question", "", f"Run {record.seq} waits at {step.node_name} (review kind: {rv.kind})."]
    if rv.kind == "environment":
        lines += [f"Check that failed: {rv.target or 'setup'}"]
        if rv.env_needed:
            lines += ["Environment names it needs: " + ", ".join(rv.env_needed)]
        from ... import base_red

        red = base_red.current(rt.engine)
        lines += ["The base branch is red now: " + (f"yes, at {red[0][:7]}" if red else "no (no known red base commit)")]
        lines += ["", "Diagnosis:", _untrusted(_cut(rv.diagnosis_md or "", CUT_BODY))]
        return lines
    if rv.questions:
        lines += ["", "Questions:", *[f"{i}. {_cut(q, CUT_LINE)}" for i, q in enumerate(rv.questions, 1)]]
    if rv.kind == "ticket_changed":
        lines += ["", "What changed in the ticket:", _untrusted(_cut(rv.change_md, CUT_BODY))]
    if rv.kind == "text_changed":
        lines += [
            "", "What changed in the ticket after the owner's OK:", _untrusted(_cut(rv.change_md, CUT_BODY)),
            "", "Only the owner decides this, in mifal. Do not answer it and do not suggest the new text.",
        ]
    if rv.kind == "screenshots":
        lines += ["", "Why the design screenshots were not taken:", _untrusted(_cut("\n".join(rv.reasons), CUT_BODY))]
    if rv.kind == "no_change":
        lines += [
            "", "The findings the Coder changed nothing for (confirmed by the check, or raised again on the same code):",
            _untrusted(_cut("\n".join(rv.reasons), CUT_BODY)),
            "", "What the Coder says:", _untrusted(_cut(rv.coder_says, CUT_BODY)),
            "", "You may suggest an answer (again, ticket_changed or stop), but never accept the findings for the owner: "
            "accepting is the owner's call, with a reason.",
        ]
    if rv.kind == "not_done":
        lines += ["", "Why the run looks unfinished:", _untrusted(_cut("\n".join(rv.reasons), CUT_BODY))]
    if rv.kind == "overlap":
        lines += ["", "Overlapping tickets:", _untrusted(_cut(json.dumps([o.model_dump() for o in rv.overlaps], default=str), CUT_BODY))]
    if rv.source_step:
        try:
            plan = (rt.paths.step_dir(record.ticket, record.seq, rv.source_step) / "output.md").read_text(
                encoding="utf-8", errors="replace")
        except OSError:
            plan = ""
        if plan.strip():
            lines += ["", f"The plan or output of {rv.source_step}:", _untrusted(_cut(plan, CUT_BODY))]
    return lines


def _owner_section(rt: Runtime, row: ManagerProblemRow) -> list[str]:
    lines = [f"## What the owner chose for other problems of kind {row.kind}", ""]
    choices = [e for e in store.events_of(rt.engine, kinds=["owner_choice"]) if store.data_of(e).get("kind") == row.kind]
    choices = [e for e in choices if e.problem_key != row.key][-MAX_HISTORY:]
    for e in choices:
        data = store.data_of(e)
        lines.append(f"- {e.at[:10]} #{e.ticket}: {_cut(e.text, CUT_LINE)} -> {data.get('result', '')[:120]}".rstrip())
    if row.kind in ("question", "environment"):  # the answers given before, for questions like this one
        for e in [e for e in store.events_of(rt.engine, kinds=["action"]) if store.data_of(e).get("action") == "answer"][-MAX_HISTORY:]:
            data = store.data_of(e)
            text = str((data.get("params") or {}).get("text") or "")
            who = "the manager" if data.get("auto") else "the owner"
            lines.append(f"- {e.at[:10]} #{e.ticket}: {who} answered: {_cut(text, CUT_LINE)}")
            choices.append(e)
    lines = lines if choices else lines + ["Nothing yet."]
    note = learn.note_text(rt, row.kind)
    if note:
        lines += ["", f"## What the owner usually does for {row.kind} (the brain's note)", "", _untrusted(note)]
    return lines


def _cause_section(rt: Runtime, row: ManagerProblemRow) -> list[str]:
    """Tickets stuck at the same time (docs/manager.md, "Causes, tickets and the watch"): what each one hit, rounds and
    evidence, and the other causes the manager knows, with their keys (for `same_as`). Evidence is read from GitHub and
    from logs: untrusted."""
    cause = causes.get(rt.engine, row.key) or {}
    lines = [
        "## Tickets stuck at the same time",
        "",
        "Find where the cause lies and say it in `origin.where`: `ticket` (this ticket's own work), `checks` (the repo's CI or "
        "tests), `mifal` (the factory itself: a step, the brief, the reviewers, the merge pass) or `unknown`. Look in mifal "
        "first: compare what these tickets share. `unknown` is a good answer; mark a guess with `sure: false`. `mifal` or "
        "`checks` needs evidence (a step, a file, a time).",
        "",
    ]
    for case in cause.get("cases") or []:
        who = f"#{case.get('ticket')}" if case.get("ticket") else "the whole line"
        lines.append(f"- {who}: `{case.get('sig')}`, {case.get('rounds')} round(s), {case.get('minutes')} min after the first"
                     + (" (hit once, joined by its signature)" if case.get("also_hit") else ""))
        for e in (case.get("evidence") or [])[:3]:
            lines.append(f"  - {_untrusted(_cut(str(e), CUT_LINE))}")
    mine = causes.kind_of(cause)
    others = [c for c in causes.load(rt.engine) if c["key"] != row.key and causes.kind_of(c) == mine]
    if others:
        lines += ["", "Other causes the manager knows (use a key as `same_as` when this one is the same cause):"]
        for c in others[-8:]:
            state = (f"fix #{c['ticket_no']} merged {str(c.get('merged_at'))[:10]}, watched" if c.get("merged_at")
                     else f"ticket #{c['ticket_no']} open" if c.get("ticket_no") else "no ticket")
            lines.append(f"- `{c['key']}`: {', '.join(c.get('sigs') or [])} ({state}{', ' + c['outcome'] if c.get('outcome') else ''})")
    return lines


def build_brief(rt: Runtime, row: ManagerProblemRow, redactor: Redactor | None = None) -> str:
    """Everything the agent needs to analyse one problem, cut to size and redacted."""
    detail = store.data_of(row)
    lines = [
        f"# Problem: {row.kind}" + (f" on #{row.ticket}" if row.ticket is not None else ""), "",
        f"Summary: {row.summary}", f"First seen: {row.first_seen}", f"Key: {row.key}",
        "Detected data: " + json.dumps(detail, default=str)[:CUT_LINE * 2],
    ]
    if row.ticket is not None:
        with Session(rt.engine) as s:
            issue = s.get(IssueRow, row.ticket)
        if issue is not None:
            lines += ["", f"## Ticket #{issue.number}: {_cut(issue.title, 200)}", "", _untrusted(_cut(issue.body, CUT_BODY))]
        lines += [""] + _run_section(rt, row.ticket)
    found = _facts_section(rt, row)
    if found:
        lines += [""] + found
    ci = _ci_section(rt, row, detail)
    if ci:
        lines += [""] + ci
    merge = _merge_section(rt, row, detail)
    if merge:
        lines += [""] + merge
    if row.kind in ("question", "environment"):
        lines += [""] + _question_section(rt, row)
    if causes.is_cause_row(row):
        lines += [""] + _cause_section(rt, row)
    lines += ["", *_board_section(rt, row), "", *_history_section(rt, row), "", *_owner_section(rt, row)]
    record = ledger.track_record_section(rt.engine, row.kind, rt.manager_clock())
    if record:
        lines += ["", *record]
    settings = load_manager(rt.project)
    offered = [n for n in actions.ACTIONS if n not in actions.INSPECTOR_ONLY and n not in actions.TRACK_ONLY and n not in actions.OWNER_CLICK and levels.level_of(settings, n) != "off"]
    if causes.is_cause_row(row):  # several tickets, one cause: nothing that changes one of them (the code adds the ticket for the cause itself)
        offered = [n for n in offered if n in causes.CARD_ACTIONS]
    heading = ["", "## Actions you may offer", ""]
    if row.ticket is not None and not causes.is_cause_row(row):
        state = _state_of(rt, row.ticket)
        offered = [n for n in offered if actions.ACTIONS[n].available(state)]
        heading += [f"The ticket's latest run is **{state or 'missing (no run)'}**. Only the actions below can run in that "
                    "state; offer nothing else.", ""]
    lines += [*heading, "Use exactly these names:", *actions.prompt_lines(offered)]
    lines += ["", "Answer with your analysis and two to four options, as the structured decision."]
    return (redactor or default_redactor()).text("\n".join(lines))


def system_prompt(rt: Runtime) -> tuple[str, Any]:
    """The agent's prompt: the repo's `agents/agent-manager.md` when it has one, else the seed that ships with mifal."""
    meta = load_agent_meta(rt.project, AGENT_FILE)
    if meta is not None:
        return meta.body, meta
    seed = (resources.files("mifal") / "seeds" / "agents" / AGENT_FILE).read_text(encoding="utf-8")
    return strip_frontmatter(seed).strip(), None


def _state_of(rt: Runtime, ticket: int) -> str | None:
    try:
        return actions.run_state(rt, ticket)
    except Exception:  # noqa: BLE001 - the brief is a best effort
        log.exception("manager: could not read the latest run of #%s", ticket)
        return None


def with_cancel_notes(rt: Runtime, row: ManagerProblemRow, decision: dict[str, Any]) -> dict[str, Any]:
    """A `close_issue` option on a ticket whose run is queued, running or waiting cancels that run first: its `why`
    says so, whatever the model wrote (the label alone can read as a plain "Close")."""
    options = list(decision.get("options") or [])
    if row.ticket is None or not any(o.get("action") == "close_issue" for o in options):
        return decision
    state = _state_of(rt, row.ticket)
    if state not in actions.ACTIVE_STATUSES:
        return decision
    note = f"(cancels the {state} run first)"
    out = dict(decision)
    out["options"] = [
        {**o, "why": f"{str(o.get('why') or '').rstrip()} {note}".strip()}
        if o.get("action") == "close_issue" and note not in str(o.get("why") or "") else o
        for o in options
    ]
    return out


def without_inapplicable(rt: Runtime, row: ManagerProblemRow, decision: dict[str, Any]) -> dict[str, Any]:
    """The decision without the options whose action the ticket's latest run state refuses (a close on a waiting run
    used to answer 409). Like `without_off_actions`: `recommended` follows its option, or points at the first one left
    with `recommended_dropped` set. A warning manager event (and a run event) names what was dropped."""
    options = list(decision.get("options") or [])
    if row.ticket is None or not options:
        return decision
    try:
        state = actions.run_state(rt, row.ticket)
    except Exception:  # noqa: BLE001 - without the state nothing is known to be refused
        log.exception("manager: could not read the latest run of #%s", row.ticket)
        return decision
    keep = [
        i for i, o in enumerate(options)
        if (a := actions.ACTIONS.get(str(o.get("action")))) is None or a.available(state)
    ]
    if len(keep) == len(options):
        return decision
    dropped = [str(options[i].get("action")) for i in range(len(options)) if i not in keep]
    text = f"Dropped {', '.join(dropped)} from the options of #{row.ticket}: its run is {state or 'missing'}, which they do not accept"
    store.add_event(
        rt.engine, "warning", text, at=rt.manager_clock(), problem_key=row.key, ticket=row.ticket, link=row.link,
        data={"dropped": dropped, "run_state": state},
    )
    record = rt.index.latest_for_issue(row.ticket)
    if record is not None:
        try:
            append_event(rt.paths, record.ticket, record.seq, "warning", text)
        except Exception:  # noqa: BLE001 - the manager event has it; a missing run event must not fail the decision
            log.exception("could not log the dropped options on %s/%s", record.ticket, record.seq)
    recommended = decision.get("recommended")
    out = dict(decision)
    out["options"] = [options[i] for i in keep]
    out["dropped_for_state"] = dropped
    if recommended in keep:
        out["recommended"] = keep.index(recommended)
    else:  # the next valid option after it is recommended now; auto-apply still skips it (the model did not pick it)
        later = [n for n, i in enumerate(keep) if isinstance(recommended, int) and i > recommended]
        out["recommended"] = later[0] if later else 0
        out["recommended_dropped"] = True
    return out


def with_unable_notes(rt: Runtime, row: ManagerProblemRow, decision: dict[str, Any]) -> dict[str, Any]:
    """A `rebase_onto_base` option cannot fix the cause when a carried commit comes after an own one: the action drops only
    the leading carried commits. The option stays, marked (`unable`, and its `why` says so); when it is the recommended one,
    the recommendation moves to another option with `recommended_dropped` set (the manager never auto-applies it)."""
    options = list(decision.get("options") or [])
    if row.ticket is None or not any(o.get("action") == "rebase_onto_base" for o in options):
        return decision
    try:
        record = rt.index.latest_for_issue(row.ticket)
        git = rt.ports.git
        if record is None or not record.branch or git is None:
            return decision
        from ...settings import load_settings

        base = record.base_branch or load_settings(rt.project).base_branch or "main"
        commits = git.commits_ahead(f"origin/{base}", f"origin/{record.branch}")
    except Exception:  # noqa: BLE001 - without the facts nothing is known to be unable
        log.exception("manager: could not read the branch of #%s", row.ticket)
        return decision
    _leading, stranded = facts.branch_split(facts.carried_subjects(commits, record.ticket))
    if not stranded:
        return decision
    shas = ", ".join(c[0][:7] for c in stranded)
    note = (f"Cannot fix the cause: {len(stranded)} carried commit(s) ({shas}) come after the ticket's own commits and stay "
            "after the rebase.")
    out = dict(decision)
    out["options"] = [
        {**o, "why": f"{note} {str(o.get('why') or '').strip()}".strip(), "unable": note} if o.get("action") == "rebase_onto_base" else o
        for o in options
    ]
    recommended = decision.get("recommended")
    if isinstance(recommended, int) and 0 <= recommended < len(options) and options[recommended].get("action") == "rebase_onto_base":
        others = [i for i, o in enumerate(options) if o.get("action") != "rebase_onto_base"]
        out["recommended"] = others[0] if others else recommended
        out["recommended_dropped"] = True
    return out


def without_off_actions(rt: Runtime, decision: dict[str, Any]) -> dict[str, Any]:
    """The decision as it is stored: the options whose action the owner turned `off` are gone, even when the agent
    returned them. `recommended` follows its option; when that one is gone it points at the first one left and
    `recommended_dropped` is set (the manager does not apply an option it did not recommend)."""
    settings = load_manager(rt.project)
    options = list(decision.get("options") or [])
    keep = [i for i, o in enumerate(options) if levels.level_of(settings, str(o.get("action"))) != "off"]
    if len(keep) == len(options):
        return decision
    recommended = decision.get("recommended")
    out = dict(decision)
    out["options"] = [options[i] for i in keep]
    if recommended in keep:
        out["recommended"] = keep.index(recommended)
    else:
        out["recommended"] = 0
        out["recommended_dropped"] = True
    return out


# ---- the calls -----------------------------------------------------------------------------------


@dataclass
class Call:
    """One agent call, valid or not."""

    model: str
    decision: ManagerDecision | None
    error: str | None
    cost_usd: float
    tokens: dict[str, int]
    event_id: int
    #: options left after the owner's `off` actions were taken out
    options: int = 0
    #: some options were taken out because the run's state refuses their action
    dropped_for_state: bool = False


class UsageLimited(Exception):
    """Claude's usage limit refused the call: nothing is recorded and nothing is retried."""


def _tokens(result: AgentResult) -> dict[str, int]:
    t = result.tokens
    return {"input": t.input, "output": t.output, "cache_read": t.cache_read, "cache_write": t.cache_write}


def runaway_decision(row: ManagerProblemRow) -> dict[str, Any]:
    """The decision for a runaway process, without a paid agent call: the processes are outside the agent's own call, so
    stopping them is the answer (#487). Same stored shape as a model's decision."""
    detail = store.data_of(row)
    return {
        "analysis": (f"A process the step {detail.get('step')} started runs on its own (pid {detail.get('pid')}, "
                     f"`{detail.get('command')}`, CPU {float(detail.get('cpu') or 0):.0f}%) and nothing waits for it."),
        "options": [
            {"action": "stop_processes", "params": {}, "label": "Stop the processes",
             "why": "They are outside the agent's call and slow every other run on the machine."},
            {"action": "wait", "params": {"minutes": 15, "for": "the process to end"}, "label": "Leave them for now",
             "why": "Only if the process is known to be doing needed work."},
        ],
        "recommended": 0, "confidence": 0.95, "escalate": False,
    }


def held_decision(row: ManagerProblemRow) -> dict[str, Any] | None:
    """The decision for a PR a run replaced whose reviews all approved and whose CI passed, without a paid agent call
    (#1186): Mark reviewed is the owner's click, recommended. None for any other problem (the agent decides)."""
    if row.kind not in HOLD_KINDS:
        return None
    hold = merge_hold.HoldFacts.from_dict(store.data_of(row).get("hold"))
    if hold is None or not hold.recommend_mark:
        return None
    return {
        "analysis": (merge_hold.text(hold, row.summary) + " The run's own reviews all approved and CI passed on the new "
                     "head, so nothing is wrong with it: the merge manager only never merges a replaced PR by itself."),
        "options": [
            {"action": "mark_reviewed", "params": {}, "label": "Mark reviewed",
             "why": f"Run {hold.replaced_by_run} replaced the head ({hold.old_head[:7]} -> {hold.new_head[:7]}); its "
                    f"{hold.reviews_total} reviews approved and CI passed. Your click, not the manager's."},
            {"action": "wait", "params": {"minutes": 15, "for": "your review"}, "label": "Leave it for now",
             "why": "Only if you want to read the diff first."},
        ],
        "recommended": 0, "confidence": 0.9, "escalate": False,
    }


def _canned(row: ManagerProblemRow) -> dict[str, Any] | None:
    return runaway_decision(row) if row.kind == "runaway_process" else held_decision(row)


async def decide_canned(rt: Runtime, key: str) -> str:
    """`decided` after recording a canned decision (a runaway process, a replaced PR ready to mark); `skipped` when the
    problem is gone or the owner turned the action off. No model is called."""
    row = store.get_problem(rt.engine, key)
    if row is None or row.state not in ("open", "handling"):
        return "skipped"
    canned = _canned(row)
    if canned is None:
        return "skipped"
    now = rt.manager_clock()
    data = without_off_actions(rt, canned)
    if not data.get("options"):
        return "skipped"
    data.update({"model": "none", "tokens": {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}, "cost_usd": 0.0, "valid": True})
    event_id = store.add_event(
        rt.engine, "decision", str(data["analysis"]), at=now, problem_key=key, ticket=row.ticket, link=row.link, data=data,
    )
    store.ledger_hook(ledger.record_decision, rt.engine, row, event_id, now)
    store.set_state(rt.engine, key, "waiting_owner", last_decision_id=event_id)
    rt.bus.attention()
    return "decided"


async def decide_runaway(rt: Runtime, key: str) -> str:
    return await decide_canned(rt, key)


async def _call(rt: Runtime, row: ManagerProblemRow, brief: str, model: str, now: datetime, effort: str = "medium") -> Call:
    """One call and its `decision` event (the event also carries a failed call's cost, which counts toward the cap)."""
    prompt, meta = system_prompt(rt)
    with tempfile.TemporaryDirectory(prefix="mifal-manager-") as tmp:
        req = AgentRequest(
            step_dir=Path(tmp), cwd=rt.project.root, role="manager", agent_file=AGENT_FILE, node_name="Board manager",
            system_prompt=prompt, prompt=brief, model=model, tools=roles.tools_for("manager", meta),
            max_turns=MAX_TURNS, timeout_s=TIMEOUT_S, max_budget_usd=CALL_BUDGET_USD,
            output_schema=output_schema(), ticket=str(row.ticket or ""), effort=effort,
        )

        def sink(_entry: TraceEntry) -> None:  # the trace of a manager call is not kept; the event has the numbers
            return None

        result: AgentResult = await rt.ports.agents.run(req, sink)
    if result.status == "usage_limited":
        raise UsageLimited(result.error or "usage limit")
    decision: ManagerDecision | None = None
    error: str | None = None
    if result.status != "ok":
        error = result.error or f"The agent ended with status {result.status}"
    else:
        try:
            decision = parse_decision(result.structured)
            if causes.is_cause_row(row) and decision.origin is None:
                raise ValueError("Invalid decision (origin): a cause card needs an origin (where the cause lies)")
        except ValueError as exc:
            decision, error = None, str(exc)
    data: dict[str, Any] = {
        "model": result.model or model, "tokens": _tokens(result), "cost_usd": result.cost_usd, "valid": decision is not None,
        "effort": effort, "prompt_sha": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
    }
    if decision is not None:
        data.update(with_cancel_notes(rt, row, with_unable_notes(rt, row, without_inapplicable(rt, row, without_off_actions(rt, decision.model_dump(mode="json"))))))
        if causes.is_cause_row(row):  # the origin line, the merge of two causes and the ticket draft are written by code
            data.update(without_off_actions(rt, causes.finish_decision(rt, row, data)))
        text = str(data.get("analysis") or decision.analysis)
    else:
        data["error"] = error
        text = f"{model}: no valid decision ({error})"
    event_id = store.add_event(
        rt.engine, "decision", text, at=now, problem_key=row.key, ticket=row.ticket, link=row.link, data=data,
    )
    return Call(model, decision, error, result.cost_usd, _tokens(result), event_id, len(data.get("options") or []), bool(data.get("dropped_for_state")))


async def _ask(rt: Runtime, row: ManagerProblemRow, brief: str, model: str, now: datetime, effort: str = "medium") -> Call:
    """A call; an invalid or failed answer is asked for once more."""
    first = await _call(rt, row, brief, model, now, effort)
    if first.decision is not None:
        return first
    log.warning("manager: %s gave no valid decision for %s: %s", model, row.key, first.error)
    return await _call(rt, row, brief, model, now, effort)


def had_owner_choice(rt: Runtime, key: str) -> bool:
    """An earlier decision was applied (by the owner or by the manager) and the cause is still there."""
    return any(store.events_of(rt.engine, problem_key=key, kinds=["owner_choice", "action"]))


#: a run waiting at a User review: the review model always has the last word after the first opinion
REVIEW_KINDS = ("question", "needs_review")


def needs_stronger_model(decision: ManagerDecision) -> bool:
    return decision.confidence < CONFIDENCE_MIN or decision.escalate


def _note_draft(rt: Runtime, row: ManagerProblemRow, decision_id: int, now: datetime) -> None:
    """Log the recommended answer of a question as a draft: it is shown, never sent (the owner clicks)."""
    event = store.get_event(rt.engine, decision_id)
    data = store.data_of(event) if event is not None else {}
    options, rec = data.get("options"), data.get("recommended")
    if not isinstance(options, list) or not isinstance(rec, int) or not 0 <= rec < len(options):
        return
    option = options[rec]
    text = (option.get("params") or {}).get("text") if isinstance(option, dict) else None
    if isinstance(option, dict) and option.get("action") == "answer" and isinstance(text, str) and text.strip():
        store.add_event(
            rt.engine, "draft", text, at=now, problem_key=row.key, ticket=row.ticket, link=row.link,
            data={"text": text, "why": str(option.get("why") or "")},
        )


async def decide(rt: Runtime, key: str) -> str:
    """Analyse one problem. Returns `decided`, `capped`, `failed` or `skipped` (nothing was called).

    `decided`: the problem is `waiting_owner` and points at the decision that is shown. `capped`: the daily budget is
    used up, so the plain item stays. `failed`: two invalid answers; an `error` event says why and the plain item stays."""
    row = store.get_problem(rt.engine, key)
    if row is None or (row.state not in ("open", "handling") and not search_pending(rt, row)):
        return "skipped"
    now = rt.manager_clock()
    if over_budget(rt, now):
        _note_cap(rt, row, now)
        return decide_unknown(rt, row, "the daily budget is used up") if causes.is_cause_row(row) else "capped"
    brief = build_brief(rt, row)
    models = load_manager(rt.project)
    first: Call | None = None
    try:
        if had_owner_choice(rt, key):  # an earlier decision did not resolve this cause: straight to the stronger model
            pair = (models.review_model, models.review_effort) if row.kind in REVIEW_KINDS else (models.escalation_model, models.escalation_effort)
            used = await _ask(rt, row, brief, pair[0], now, pair[1])
            final = used
        else:
            used = await _ask(rt, row, brief, models.model, now, models.effort)
            final = used
            review = row.kind in REVIEW_KINDS
            if used.decision is not None and (review or needs_stronger_model(used.decision)) and not over_budget(rt, now):
                pair = (models.review_model, models.review_effort) if review else (models.escalation_model, models.escalation_effort)
                stronger = await _ask(rt, row, brief, pair[0], now, pair[1])
                if stronger.decision is not None:  # Opus's answer is the one that is shown
                    final, first = stronger, used
                else:
                    log.warning("manager: The stronger model failed on %s; the first answer stays", key)
    except UsageLimited:
        return "skipped"
    if final.decision is None:
        store.add_event(
            rt.engine, "error", f"The manager could not decide: {final.error}", at=now, problem_key=key,
            ticket=row.ticket, link=row.link, data={"decide_failed": True, "model": final.model},
        )
        return decide_unknown(rt, row, "no valid answer") if causes.is_cause_row(row) else "failed"
    if causes.is_cause_row(row):
        causes.apply_same_as(rt, row, final.event_id)
    if final.options < 1 and final.dropped_for_state:
        # every option is refused by the run's state: the analysis is shown with Discuss and Dismiss only
        store.set_state(rt.engine, key, "waiting_owner", last_decision_id=final.event_id)
        rt.bus.attention()
        return "decided"
    if final.options < 1:  # every option is turned off: the plain item stays
        why = "no option left that is turned on"
        store.add_event(
            rt.engine, "error", f"The manager had {why}", at=now, problem_key=key,
            ticket=row.ticket, link=row.link, data={"decide_failed": True, "model": final.model},
        )
        return "failed"
    escalated = first is not None or final.model in (models.escalation_model, models.review_model)
    store.ledger_hook(
        ledger.record_decision, rt.engine, row, final.event_id, now,
        first.event_id if first is not None else None, escalated,
    )
    track.write_brief(rt.engine, rt.project, final.event_id, brief)  # the eval snapshots read it
    store.set_state(rt.engine, key, "waiting_owner", last_decision_id=final.event_id)
    if row.kind == "question":
        _note_draft(rt, row, final.event_id, now)
    rt.bus.attention()
    return "decided"


def search_pending(rt: Runtime, row: ManagerProblemRow) -> bool:
    """A cause card shown without the search for its cause (budget used up, or no valid answer): it is searched again in
    the same card once there is budget."""
    if row.state != "waiting_owner" or not causes.is_cause_row(row):
        return False
    event = store.get_event(rt.engine, row.last_decision_id)
    return event is not None and bool(store.data_of(event).get("search_pending"))


def decide_unknown(rt: Runtime, row: ManagerProblemRow, why: str) -> str:
    """The card made by code, without a model: "Cause: unknown (the search did not run)". Not repeated while it stands."""
    if search_pending(rt, row):
        return "capped"
    now = rt.manager_clock()
    data = without_off_actions(rt, causes.unknown_decision(causes.get(rt.engine, row.key) or {}, f"the search did not run: {why}"))
    event_id = store.add_event(
        rt.engine, "decision", str(data["analysis"]), at=now, problem_key=row.key, ticket=row.ticket, link=row.link, data=data,
    )
    store.ledger_hook(ledger.record_decision, rt.engine, row, event_id, now)
    store.set_state(rt.engine, row.key, "waiting_owner", last_decision_id=event_id)
    rt.bus.attention()
    return "decided"


def _recent_failure(rt: Runtime, key: str, now: datetime) -> bool:
    for e in reversed(store.events_of(rt.engine, problem_key=key, kinds=["error"])):
        if store.data_of(e).get("decide_failed"):
            at = _at(e)
            return at is not None and now - at < FAIL_BACKOFF
    return False


def _settled(rt: Runtime, key: str, now: datetime) -> bool:
    """The owner's last choice for this problem is older than `SETTLE`."""
    choices = store.events_of(rt.engine, problem_key=key, kinds=["owner_choice", "action"])
    at = _at(choices[-1]) if choices else None
    if at is None:
        return True
    data = store.data_of(choices[-1])
    minutes = (data.get("params") or {}).get("minutes") if data.get("action") == "wait" else None
    window = timedelta(minutes=minutes) if isinstance(minutes, int) and 0 < minutes <= WAIT_MAX_MIN else SETTLE
    return now - at >= window


async def decide_pending(rt: Runtime) -> int:
    """After a sweep: decide every open problem, and every problem the owner handled that is still there after `SETTLE`.
    One at a time. Returns how many got a decision. Nothing happens while the manager is off."""
    if not manager_enabled(rt.project):
        return 0
    now = rt.manager_clock()
    decided = 0
    for row in store.list_problems(rt.engine):
        if row.state in store.UNRESOLVED and causes.is_cause_row(row):
            cause = causes.get(rt.engine, row.key)
            if cause is not None and (cause.get("ticket_no") or cause.get("reported")):
                try:  # its ticket is open: a second case is a comment on it, and the ticket is not offered again
                    await causes.post_cases(rt, row.key)
                except Exception:  # noqa: BLE001 - tried again on the next pass
                    log.exception("manager: could not add a case to the ticket of %s", row.key)
                continue
        pending = search_pending(rt, row)
        if pending and over_budget(rt, now):
            continue
        if row.kind in ("inspector", "track_record") or (row.state not in ("open", "handling") and not pending) or _recent_failure(rt, row.key, now):
            continue  # (an inspector suggestion is the umbrella inspector's: the board manager never decides on it)
        if row.state == "handling" and not _settled(rt, row.key, now):
            continue
        try:
            decided_now = await (decide_canned if _canned(row) is not None else decide)(rt, row.key)
            if decided_now == "decided":
                decided += 1
                await auto.maybe_auto(rt, row.key)  # the owner's `auto` actions; otherwise the owner sees a button
        except Exception as exc:  # noqa: BLE001 - one problem never stops the others
            log.exception("manager: deciding %s failed", row.key)
            store.add_event(
                rt.engine, "error", f"The manager could not decide: {exc}", at=now, problem_key=row.key,
                ticket=row.ticket, link=row.link, data={"decide_failed": True},
            )
    return decided
