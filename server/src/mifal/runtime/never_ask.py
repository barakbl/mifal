"""Never ask (docs/autonomous-umbrella.md, "Never ask"): what an autonomous umbrella does where "Run as one" would wait.

Three parts, all glue over what the engine has:

1. `ANSWERS`: one rule for each kind of User review (`ReviewKind`). `RunExecutor._wait_for_answer` asks it when the run belongs
   to an autonomous umbrella (`integration.is_autonomous`); the answer is stored as a person's would be, with
   `answer_source: "autonomous"`, written to the umbrella's log, and the run goes on in the same slot.
2. A sub-ticket whose run failed gets one new run with a stronger Coder that is told why the first one failed. When that fails
   too, the ticket is **set aside**: its run ends `cancelled` with reason `set_aside`, the umbrella goes on, and the tickets that
   wait for it go on as if it were done.
3. The brief sections that tell the second try why the first failed and the other tickets what was set aside.

The tries and the set-aside tickets are one settings row per umbrella (`autonomous_runs:<n>`), apart from `umbrella_mode:<n>`:
the phases of `integration` save a copy of that row they read before an await, and would overwrite what is written here."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, get_args

from sqlmodel import Session, select

from .. import autonomy, model_override, question_shape
from ..db import IssueRow, RunRow, SettingRow
from ..schemas import ReviewKind, StepReview, WebChoice
from . import integration, states
from .deliver import RunFailure
from .labels import FAILED
from .runindex import now_iso, save_record

log = logging.getLogger("mifal.runtime")

KEY_PREFIX = "autonomous_runs:"
#: what a question gets when the Planner has no recommended answer
YOURS = "Yours to decide: take the simplest choice that fits the goal"
GOES_ON = "Autonomous umbrella: nobody was asked, mifal went on. The gate checks the result."
#: failures that stay as they are in an autonomous umbrella (the usage limit and a full disk wait; a stop is a person's)
KEPT = ("usage_limit", "disk_full", "cancelled", "replan", "stack_paused", "run_held")
_EXCERPT = 1500
_MORE_TIME_MAX = 240  # `more_time_answer_ok`: 1 to 240 minutes


@dataclass
class Answer:
    """What a rule answers: the stored answers and note, the reason for the log, and "set aside" for a stop with no answer."""

    text: str
    answers: list[str] = field(default_factory=list)
    note: str = ""
    web_choices: list[WebChoice] = field(default_factory=list)
    set_aside: bool = False


Rule = Callable[[StepReview, Any], Answer]


# ------------------------------------------------------------------ the table


def _questions(review: StepReview, record: Any) -> Answer:
    answers: list[str] = []
    parts: list[str] = []
    items = review.question_items or []
    for q in items:
        opt = question_shape.recommended_option(q)
        pick = (opt.label or opt.id) if opt is not None else (q.recommended or "")
        answers.append(pick.strip() or YOURS)
        parts.append(f"{(q.question or q.about).strip()[:120]} -> {answers[-1][:120]}")
    for text in review.questions[len(items):]:
        answers.append(YOURS)
        parts.append(f"{text.strip()[:120]} -> {YOURS}")
    return Answer("took the Planner's recommended answer: " + "; ".join(parts), answers=answers, note=GOES_ON)


def _go_on(text: str, *answers: str) -> Rule:
    return lambda review, record: Answer(text, answers=list(answers), note=GOES_ON)


def _approval(review: StepReview, record: Any) -> Answer:
    denied = _deny_open(review)
    text = "went on with the plan" + ("; no new websites: " +", ".join(c.host for c in denied) if denied else "")
    return Answer(text, note=GOES_ON, web_choices=denied)


def _deny_open(review: StepReview) -> list[WebChoice]:
    return [WebChoice(host=q.host, choice="deny") for q in review.web_hosts if q.status == "open"]


def _screenshots(review: StepReview, record: Any) -> Answer:
    why = "; ".join(review.reasons)
    return Answer(
        "went on without the screenshots" + (f": {why}" if why else ""), answers=["accept"],
        note="Autonomous umbrella: nobody was asked. The gate checks the screens.",
    )


def _environment(review: StepReview, record: Any) -> Answer:
    return Answer(f"went on without fixing the environment problem of {review.target or 'a step'}", note=GOES_ON)


def _not_done(review: StepReview, record: Any) -> Answer:
    missing = "; ".join(review.reasons)
    return Answer(f"delivered what is there. Missing, for the gate: {missing or 'not said'}", answers=["merge"], note=GOES_ON)


def _no_change(review: StepReview, record: Any) -> Answer:
    missing = "; ".join(review.reasons)
    return Answer(
        f"delivered what is there. Findings left, for the gate: {missing or 'not said'}", answers=["accept"],
        note="Autonomous umbrella: nobody was asked; delivered as it is. The gate checks the findings.",
    )


def _web_access(review: StepReview, record: Any) -> Answer:
    denied = _deny_open(review)
    return Answer("kept the websites blocked: " + ", ".join(c.host for c in denied), note=GOES_ON, web_choices=denied)


def _had_more_time(record: Any, node: str | None) -> bool:
    """This table already said yes to more time for the node. Not `extra_s`: the automatic extensions for progress add to it too."""
    return any(
        s.review is not None and s.review.kind == "more_time" and s.review.target == node and s.review.answer_source == "autonomous"
        and any(a.startswith("extend:") for a in s.review.answers)
        for s in record.steps
    )


def _more_time(review: StepReview, record: Any) -> Answer:
    st = record.step_time.get(review.target or "") if record is not None else None
    if st is None or _had_more_time(record, review.target):
        return Answer("gave no more time: the step had more time once already", answers=["stop"])
    minutes = min(max(st.base_s // 60, 1), _MORE_TIME_MAX)
    return Answer(f"gave {minutes} more minutes, once", answers=[f"extend:{minutes}"])


def _set_aside(what: str) -> Rule:
    return lambda review, record: Answer(f"set the ticket aside: {what}", set_aside=True)


ANSWERS: dict[str, Rule] = {
    "questions": _questions,
    "verify": _go_on("closed the ticket: the Coder found nothing to change; the gate checks it"),
    "approval": _approval,
    "screenshots": _screenshots,
    "environment": _environment,
    "not_done": _not_done,
    "no_change": _no_change,
    "overlap": _go_on("went on with the plan as it is", "go"),
    "ticket_changed": _go_on("went on with the text from the start", "ignore"),
    "text_changed": _go_on("went on with the text from the start", "old"),
    "web_access": _web_access,
    "more_time": _more_time,
    "studio": _set_aside("it needs a person in the design studio"),
    "net": _set_aside("it needs a person at the safety net"),
}


def unanswered_kinds() -> list[str]:
    """The kinds of `ReviewKind` that have no rule (the guard test fails on a name in this list)."""
    return [k for k in get_args(ReviewKind) if k not in ANSWERS]


def applies(engine: Any, record: Any) -> bool:
    """The run belongs to an autonomous umbrella (the umbrella's own runs and its tickets' runs)."""
    return record.ticket.isdigit() and integration.is_autonomous(engine, int(record.ticket))


def decide(review: StepReview, record: Any) -> Answer:
    """The answer for `review`. `LookupError` for a kind with no rule (never in production: the guard test)."""
    rule = ANSWERS.get(review.kind)
    if rule is None:
        raise LookupError(f"never ask has no answer for the review kind {review.kind!r}")
    return rule(review, record)


def store(review: StepReview, answer: Answer) -> None:
    """Write the answer like a person's: `answered_at`, `answer_source: autonomous`, no `answered_by`."""
    review.answers, review.note, review.web_choices = list(answer.answers), answer.note, list(answer.web_choices)
    review.answered_at, review.answer_source, review.answered_by = now_iso(), "autonomous", None


# ------------------------------------------------------------------ the log


def umbrella_of(engine: Any, ticket: int) -> int | None:
    """The autonomous umbrella a ticket is in: its own number for the umbrella, else its parent."""
    if integration.is_autonomous(engine, ticket):
        return integration.umbrella_of_sub(engine, ticket) or ticket
    return None


def log_row(env: Any, ticket: int, kind: str, text: str) -> None:
    """One row of the umbrella's log (`autonomous.log_event`). A umbrella with no run to log to yet is only noted in the
    server log: the answer is stored in the run all the same."""
    from .. import autonomous  # late: it imports the runtime

    umbrella = umbrella_of(env.engine, ticket)
    if umbrella is None:
        return
    shim = SimpleNamespace(paths=env.paths, index=env.index)
    try:
        autonomous.log_event(shim, umbrella, kind, text, ticket=ticket)
    except (LookupError, OSError) as exc:
        log.warning("autonomous umbrella #%s: could not write the log row: %s", umbrella, exc)


# ------------------------------------------------------------------ the stored tries


def _load(engine: Any, umbrella: int) -> dict[str, Any]:
    with Session(engine) as s:
        row = s.get(SettingRow, f"{KEY_PREFIX}{umbrella}")
    try:
        data = json.loads(row.value_json) if row is not None else {}
    except ValueError:
        data = {}
    data = data if isinstance(data, dict) else {}
    return {"tries": dict(data.get("tries") or {}), "set_aside": dict(data.get("set_aside") or {})}


def _save(engine: Any, umbrella: int, data: dict[str, Any]) -> None:
    with Session(engine) as s:
        s.merge(SettingRow(key=f"{KEY_PREFIX}{umbrella}", value_json=json.dumps(data)))
        s.commit()


def tries_of(engine: Any, umbrella: int) -> dict[str, dict[str, Any]]:
    return _load(engine, umbrella)["tries"]


def _revived(engine: Any, ticket: int, seq: int) -> bool:
    """The ticket has a newer run than the one that was set aside, and it is not failed or cancelled (a person retried it, and it
    runs or merged). A newer run that fails is set aside again with its own sequence number."""
    with Session(engine) as s:
        rows = s.exec(select(RunRow).where(RunRow.issue_number == ticket, RunRow.seq > seq, RunRow.kind == "issue")).all()
    return any(not states.is_failed_or_cancelled(r.status) for r in rows)


def set_aside_of(engine: Any, umbrella: int) -> dict[int, dict[str, Any]]:
    """The tickets set aside in the umbrella: number -> {seq, reason}. A ticket that was retried and runs or merged since is not."""
    return {
        int(n): v for n, v in _load(engine, umbrella)["set_aside"].items() if not _revived(engine, int(n), int(v.get("seq", 0)))
    }


def is_set_aside(engine: Any, ticket: int) -> bool:
    """`ticket` is a ticket of an autonomous umbrella and was set aside in it (and has not run again since)."""
    umbrella = integration.umbrella_of_sub(engine, ticket)
    return umbrella is not None and ticket in set_aside_of(engine, umbrella)


def output_excerpt(paths: Any, record: Any, step_id: str | None) -> str:
    """The end of the output of the step that failed, for the second try to read ("" when there is none)."""
    step = next((s for s in record.steps if s.id == step_id), None) if step_id else None
    if step is None or not step.files.output:
        return ""
    try:
        text = (paths.step_dir(record.ticket, record.seq, step.id) / step.files.output).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return text.strip()[-_EXCERPT:]


def _why(record: Any, failure: RunFailure, excerpt: str) -> dict[str, Any]:
    step = next((s for s in record.steps if s.id == failure.step), None)
    return {
        "reason": failure.reason, "message": failure.message[:600], "step": step.node_name if step is not None else "",
        "excerpt": excerpt,
    }


def on_failure(env: Any, record: Any, failure: RunFailure) -> tuple[str, RunFailure]:
    """What the run that failed ends as, in an autonomous umbrella: (status, failure). The first failure of a ticket is
    kept as it is and writes the reason down for the second try; a later one (or a stop with no answer) sets the ticket
    aside: `cancelled` with reason `set_aside`. The umbrella's own runs, a run of another kind and the kept reasons are
    not touched. Written before the record is saved, so a restart finds it."""
    n = int(record.ticket) if record.ticket.isdigit() else 0
    umbrella = integration.umbrella_of_sub(env.engine, n) if n else None
    if umbrella is None or record.kind != "issue" or failure.reason in KEPT or not integration.is_autonomous(env.engine, n):
        return "failed", failure
    data = _load(env.engine, umbrella)
    first = data["tries"].get(str(n))
    if failure.reason == "set_aside" or (first is not None and int(first["seq"]) < record.seq):
        why = failure.message if failure.reason == "set_aside" else f"it failed twice: {failure.message}"
        _put_aside(env, data, umbrella, n, record.seq, why)
        return "cancelled", RunFailure("set_aside", f"Set aside: {why}", failure.step)
    if first is None:
        data["tries"][str(n)] = {"seq": record.seq, **_why(record, failure, output_excerpt(env.paths, record, failure.step))}
        _save(env.engine, umbrella, data)
        log_row(env, n, "decided", f"#{n}: run {record.seq} failed ({failure.message[:200]}). One more try with a stronger model.")
    return "failed", failure


def log_risky_decisions(env: Any, record: Any) -> None:
    """A ticket of the umbrella goes into the shared branch with no mark and no wait for its high-risk decisions: each one
    is a row of the log. Only for a ticket of the umbrella (its own runs go to the base branch with the owner's mark)."""
    n = int(record.ticket) if record.ticket.isdigit() else 0
    if not n or record.kind != "issue" or integration.umbrella_of_sub(env.engine, n) is None:
        return
    try:
        risky = autonomy.high_risk(autonomy.plan_decisions(env.project, record))
    except (OSError, ValueError) as exc:
        log.warning("autonomous umbrella: could not read the decisions of #%s: %s", n, exc)
        return
    for d in risky:
        log_row(env, n, "decided", f"#{n}: goes into the shared branch with no wait. High-risk decision: {d.title}: {d.choice}")


def _put_aside(env: Any, data: dict[str, Any], umbrella: int, ticket: int, seq: int, why: str) -> None:
    data["set_aside"][str(ticket)] = {"seq": seq, "reason": why[:600]}
    _save(env.engine, umbrella, data)
    log_row(env, ticket, "set_aside", f"#{ticket} is set aside: {why[:400]}. The umbrella goes on; the gate tries it once more.")


# ------------------------------------------------------------------ the second try


def _stronger(rt: Any, number: int) -> None:
    """The Coder of the ticket runs on Opus; when it did already, one effort level up. Applies at its next Coder step."""
    before = model_override.current_pair(rt.engine, rt.project, rt.store, number)
    if before is None:
        return
    efforts = model_override.EFFORTS
    if before.model == "opus":
        i = efforts.index(before.effort) if before.effort in efforts else efforts.index("medium")
        model, effort = "opus", efforts[min(i + 1, len(efforts) - 1)]
    else:
        model, effort = "opus", before.effort
    model_override.set_ticket(rt.engine, number, model, effort)
    after = model_override.current_pair(rt.engine, rt.project, rt.store, number)
    if after is not None and (before.model, before.effort) != (after.model, after.effort):
        model_override.add_pending(rt.engine, number, before, after, by="mifal")


_SWEEPING: set[int] = set()  # id of the runtimes whose sweep is in flight


async def sweep(rt: Any) -> None:
    """Start the second try of every ticket of an autonomous umbrella whose latest run failed, and set aside the one that
    failed twice without `_finish` (a crash). Safe to repeat and after a restart: the stored sequence number of the first
    failure says which run was the first, so a run is never tried more than once."""
    if id(rt) in _SWEEPING:
        return
    _SWEEPING.add(id(rt))
    try:
        for umbrella in integration.integrated_umbrellas(rt.engine):
            if integration.state(rt.engine, umbrella).get("autonomous") is not True:
                continue
            for n in integration.sub_numbers(rt.engine, umbrella):
                try:
                    await _sweep_ticket(rt, umbrella, n)
                except Exception:  # noqa: BLE001 - bookkeeping on top of the runs: the next pass repeats it
                    log.warning("autonomous umbrella #%s: could not look at #%s", umbrella, n, exc_info=True)
    finally:
        _SWEEPING.discard(id(rt))


async def _end_aside(rt: Any, env: Any, data: dict[str, Any], umbrella: int, record: Any, why: str) -> None:
    """Set the ticket aside where no `_finish` did: write the entry, end its latest run as `cancelled` with reason `set_aside` (it
    is not "Failed" on the board and has no Inbox card) and drop the `failed` label."""
    n = int(record.ticket)
    _put_aside(env, data, umbrella, n, record.seq, why)
    rt._end_unstarted(record, "set_aside", f"Set aside: {why}", status="cancelled")
    gh = rt.ports.github
    if gh is None or record.issue is None:
        return
    try:
        await asyncio.to_thread(gh.remove_labels, record.issue.number, [FAILED])
    except Exception as exc:  # noqa: BLE001 - cosmetic: the ticket is set aside either way
        log.info("could not remove the failed label of #%s: %s", n, exc)
        return
    record.labels = [h for h in record.labels if h != FAILED]
    save_record(rt.paths, record)


MERGE_LINE_FIX = ("conflict", "checks")  # the feedback kinds the merge line makes for its own fix run


def is_merge_line_run(kind: str | None, feedback_kind: str | None) -> bool:
    """A ticket run that the merge line's outcome belongs to: its own run, or a fix run the merge line made (not a send-back, a review)."""
    return kind == "issue" or (kind == "feedback" and feedback_kind in MERGE_LINE_FIX)


def _cannot_merge(rt: Any, n: int, latest: Any) -> str | None:
    """Why the PR of ticket `n` can't be merged (#1571), else None: the run succeeded and the merge line gave up on its PR (or
    the PR was closed without merging), or the merge line's own fix run failed. None while a merge stage runs, while the
    umbrella is on hold, when the PR is merged, and for a stop that waits for a person (`KEPT`)."""
    from .. import merge_manager

    if rt.merge_stage_active(n) or integration.on_hold(rt.engine, integration.umbrella_of_sub(rt.engine, n) or 0):
        return None
    pr = latest.pr
    if pr is not None and pr.state == "merged":
        return None
    kind = latest.feedback.kind if latest.feedback is not None else None
    if latest.kind in ("issue", "feedback") and latest.status == "succeeded":
        if pr is not None and pr.state == "closed":
            return "its PR was closed without merging"
        return merge_manager.gave_up(rt.engine, n, latest.finished_at)
    if latest.kind == "feedback" and kind in MERGE_LINE_FIX and latest.status == "failed" and not (latest.error is not None and latest.error.reason in KEPT):
        why = merge_manager.gave_up(rt.engine, n, None)
        return why or "the merge line's fix run failed: " + (latest.error.message if latest.error is not None else "no reason")
    return None


async def _sweep_merge(rt: Any, umbrella: int, n: int, latest: Any, reason: str) -> None:
    """A ticket whose PR can't merge gets the same one second try as a failed run (fresh branch, stronger Coder), then it is
    set aside with the reason."""
    data = _load(rt.engine, umbrella)
    aside = data["set_aside"].get(str(n))
    if aside is not None and int(aside["seq"]) >= latest.seq:
        return
    env = SimpleNamespace(engine=rt.engine, paths=rt.paths, index=rt.index)
    first = data["tries"].get(str(n))
    if first is not None and int(first["seq"]) < latest.seq:  # the second try can't merge either
        _put_aside(env, data, umbrella, n, latest.seq, f"its PR could not be merged: {reason}")
        data = _load(rt.engine, umbrella)
        data["set_aside"][str(n)]["merge"] = True
        _save(rt.engine, umbrella, data)
        return
    excerpt = (rt._merge_failure_text(n) or reason)[-_EXCERPT:]  # noqa: SLF001 - read before the new run clears the merge state
    if first is None:
        data["tries"][str(n)] = {"seq": latest.seq, "reason": "merge_failed", "message": reason[:600], "step": "Merge", "excerpt": excerpt}
        _save(rt.engine, umbrella, data)
    _stronger(rt, n)
    try:
        await rt.retry_issue(n, "scratch", ask_replace=False, confirm_replace=True, cannot_merge=True)
    except Exception as exc:  # noqa: BLE001 - no second run could be made: the ticket is set aside, the umbrella goes on
        _put_aside(env, data, umbrella, n, latest.seq, f"its PR could not be merged ({reason}) and the second try could not start: {str(exc)[:200]}")
        data = _load(rt.engine, umbrella)
        data["set_aside"][str(n)]["merge"] = True
        _save(rt.engine, umbrella, data)
        return
    log_row(env, n, "decided", f"#{n}: its PR could not be merged ({reason[:200]}). Started the second try with a stronger model.")


async def _sweep_ticket(rt: Any, umbrella: int, n: int) -> None:
    latest = rt.index.latest_for_issue(n)
    if latest is None:
        return
    if latest.kind != "issue" or latest.status != "failed":
        with Session(rt.engine) as s:
            row = s.get(IssueRow, n)
        if row is not None and row.state == "closed":
            return
        reason = _cannot_merge(rt, n, latest)
        if reason is not None:
            await _sweep_merge(rt, umbrella, n, latest, reason)
        return
    if latest.error is not None and latest.error.reason in KEPT:
        return
    with Session(rt.engine) as s:
        row = s.get(IssueRow, n)
    if row is not None and row.state == "closed":
        return
    data = _load(rt.engine, umbrella)
    aside = data["set_aside"].get(str(n))
    if aside is not None and int(aside["seq"]) >= latest.seq:
        return
    env = SimpleNamespace(engine=rt.engine, paths=rt.paths, index=rt.index)
    first = data["tries"].get(str(n))
    record = rt.index.load(latest.ticket, latest.seq)
    if first is not None and int(first["seq"]) < latest.seq:  # the second try failed and `_finish` did not see it
        why = latest.error.message if latest.error is not None else "the run failed"
        await _end_aside(rt, env, data, umbrella, record, f"it failed twice: {why}")
        return
    if first is None:  # the run ended without `_finish` (a crash, an unstarted run): this is its first failure
        failure = RunFailure(
            record.error.reason if record.error is not None else "step_error",
            record.error.message if record.error is not None else "the run failed", record.error.step if record.error else None,
        )
        data["tries"][str(n)] = {"seq": latest.seq, **_why(record, failure, output_excerpt(rt.paths, record, failure.step))}
        _save(rt.engine, umbrella, data)
    _stronger(rt, n)
    states = [x.status == "succeeded" for x in record.lane_steps]  # #1583: a lane with built steps goes on at the first one that is not
    mode = "resume" if any(states) and not all(states) else "scratch"  # (a scratch run resets the branch and loses their commits)
    try:
        await rt.retry_issue(n, mode, ask_replace=False)
    except Exception as exc:  # noqa: BLE001 - no second run could be made: the ticket is set aside, the umbrella goes on
        await _end_aside(rt, env, _load(rt.engine, umbrella), umbrella, record, f"the second try could not start: {str(exc)[:200]}")
        return
    log_row(env, n, "decided", f"#{n}: started the second try with a stronger model.")


# ------------------------------------------------------------------ what the agents are told


def brief_notes(engine: Any, ticket: int, seq: int) -> str:
    """The sections of the Planner's and the Coder's brief: why the first try of this ticket failed (when this run is the
    second try), and which tickets of the umbrella were set aside and what is missing because of that. "" outside an
    autonomous umbrella."""
    umbrella = integration.umbrella_of_sub(engine, ticket)
    if umbrella is None or not integration.is_autonomous(engine, ticket):
        return ""
    data = _load(engine, umbrella)
    parts: list[str] = []
    first = data["tries"].get(str(ticket))
    if first is not None and int(first["seq"]) < seq:
        what = "succeeded, but its PR could not be merged" if first.get("reason") == "merge_failed" else "failed"
        lines = [
            "## The first try failed",
            f"Run {first['seq']} of this ticket {what}, so this is the second and last try. Read why before you plan, and do "
            "not do the same again.",
            f"- Reason: {first.get('reason', '')}: {first.get('message', '')}",
        ]
        if first.get("step"):
            lines.append(f"- Failed at: {first['step']}")
        if first.get("excerpt"):
            lines += ["- The end of its output:", "```", str(first["excerpt"]), "```"]
        parts.append("\n".join(lines))
    aside = {str(n): v for n, v in set_aside_of(engine, umbrella).items() if n != ticket}
    if aside:
        with Session(engine) as s:
            titles = {n: (s.get(IssueRow, int(n)).title if s.get(IssueRow, int(n)) is not None else "") for n in aside}
        lines = [
            "## Set aside in this umbrella",
            "These tickets failed twice and were set aside. Your ticket goes on as if they were done: what they would have "
            "delivered is missing. Do not build it yourself unless your own ticket needs it; the gate tries them once more.",
        ]
        lines += [f"- #{n} {titles[n]}: {v.get('reason', '')}" for n, v in sorted(aside.items(), key=lambda kv: int(kv[0]))]
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


def set_aside_lines(engine: Any, umbrella: int) -> list[str]:
    """One line for each ticket set aside, for the final PR."""
    return [f"- #{n}: {v.get('reason', '')}" for n, v in sorted(set_aside_of(engine, umbrella).items())]


__all__ = ["ANSWERS", "Answer", "applies", "decide", "on_failure", "sweep", "unanswered_kinds"]
