"""The manager's track record turned into two offers to the owner (docs/manager.md, "Learning").

Both are manager items of the kind `track_record`: a problem in the manager store with state `waiting_owner` and one
`decision` event, like the inspector's suggestions. They have the Inbox, the attention list, Telegram, Dismiss and Undo
for free, and they exist because an action at level `auto` never reaches the Inbox. The manager changes no level and
sends nothing itself: a person's click does.

- **Demotion offer**: an action at level `auto` was `undone` or `failed` twice for one kind in 30 days, with no promotion
  of it since: "Stop doing <action> automatically for <kind>?". Approve sets the level to `suggest`.
- **Model check** (#1070): once per `review_model` (key `track:model:<model>`), after 20 items that the review model decided
  after Sonnet's first opinion (or 60 days and 5): agreement, the cases that differed, the cost. Keep it, go back to
  Sonnet in this repo, or ask again after 20 more items. Computed from the ledger and the events, no model call.
- **Harness review**: once per kind and `prompt_sha`, after 3 overrules in a row, or 3 applied recommendations that failed
  or were undone in 30 days. Options: teach this repo, fix the prompt in this repo, report to mifal.

Every ledger row keeps the redacted brief it was decided on (`briefs/<row id>.md`); the rows that were overruled and then
worked, or whose recommendation failed, export as eval snapshot cases."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlmodel import Session, col, select

from ...db import SuggestionRow
from ...settings import load_manager, load_repo_settings
from ...util import atomic_write
from .. import redact
from . import detect, levels, ledger, store

if TYPE_CHECKING:
    from ...config import Project
    from ..engine import Runtime

log = logging.getLogger("mifal.manager")

KIND = "track_record"
#: failures or undos of an automatic action (and misses of the recommendation) before an offer
DEMOTE_AFTER = 2
REVIEW_AFTER = 3
WINDOW = timedelta(days=30)
#: mifal's own repo: "Fix the prompt in this repo" and "Report to mifal" are the same ticket there
MIFAL_REPO = "barakbl/mifal"
#: the ticket and report carry the snapshots in a collapsed block, cut to this many characters
SNAPSHOT_LIMIT = 12000
BRIEF_CUT = 3000
CASE_CUT = 300
#: the repo's own copy of the seed prompt (`.mifal/agents/agent-manager.md`)
AGENT_FILE = "agent-manager.md"
SNAPSHOT_DIR = Path("server") / "tests" / "manager_evals" / "snapshots"


# ---- the briefs ------------------------------------------------------------------------------------


def briefs_dir(project: Project) -> Path:
    return project.mifal_dir / "runtime" / "manager" / "briefs"


def brief_path(project: Project, row_id: int) -> Path:
    return briefs_dir(project) / f"{row_id}.md"


def write_brief(engine: Any, project: Project, decision_event_id: int | None, brief: str) -> bool:
    """Keep the (already redacted) brief of the ledger row of this decision. False when there is no row. Never raises."""
    try:
        with Session(engine) as s:
            row = s.exec(select(SuggestionRow).where(SuggestionRow.decision_event_id == decision_event_id)).first()
        if row is None or row.id is None:
            return False
        atomic_write(brief_path(project, row.id), redact.default_redactor().text(brief))
        return True
    except Exception:  # noqa: BLE001 - a brief that cannot be kept must not stop the decision
        log.exception("manager: could not keep the brief of decision %s", decision_event_id)
        return False


def read_brief(project: Project, row_id: int | None) -> str | None:
    if row_id is None:
        return None
    try:
        return brief_path(project, row_id).read_text(encoding="utf-8")
    except OSError:
        return None


def delete_briefs(project: Project, row_ids: list[int]) -> None:
    for row_id in row_ids:
        try:
            brief_path(project, row_id).unlink(missing_ok=True)
        except OSError:
            log.warning("manager: could not delete the brief of row %s", row_id)


# ---- helpers ---------------------------------------------------------------------------------------


def _cut(text: Any, n: int = CASE_CUT) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _rows(engine: Any, **where: Any) -> list[SuggestionRow]:
    with Session(engine) as s:
        q = select(SuggestionRow).where(SuggestionRow.role == ledger.ROLE)
        for name, value in where.items():
            q = q.where(getattr(SuggestionRow, name) == value)
        return list(s.exec(q.order_by(col(SuggestionRow.at), col(SuggestionRow.id))).all())


def _newest_first(rows: list[SuggestionRow]) -> list[SuggestionRow]:
    return sorted(rows, key=lambda r: (r.at, r.id or 0), reverse=True)


def _within(row: SuggestionRow, now: datetime) -> bool:
    when = ledger._dt(row.applied_at or row.at)  # noqa: SLF001
    return when is not None and now - when <= WINDOW


def overruled(row: SuggestionRow) -> bool:
    """The recommendation was not taken: another option was chosen, or the item was dismissed."""
    return row.recommended is not None and (row.agreed is False or row.outcome == "dismissed")


def is_mifal_repo(project: Project) -> bool:
    from ...vcs.git import GitCli

    slug = load_repo_settings(project).repo or GitCli(project.root).origin_repo()
    return bool(slug) and slug.lower() == MIFAL_REPO


def has_own_prompt(project: Project) -> bool:
    return (project.agents_dir / AGENT_FILE).is_file()


# ---- the demotion offer ----------------------------------------------------------------------------


def _last_promotion(engine: Any, action: str, kind: str) -> datetime | None:
    last: datetime | None = None
    for e in store.events_of(engine, kinds=["owner_choice"]):
        data = store.data_of(e)
        if data.get("promoted") and data.get("promoted_action") == action and data.get("kind") == kind:
            when = ledger._dt(e.at)  # noqa: SLF001
            if when is not None and (last is None or when > last):
                last = when
    return last


def demotion_candidates(rt: Runtime, now: datetime) -> list[tuple[str, str, list[SuggestionRow]]]:
    """(kind, action, the failed or undone automatic cases, newest first) where the offer is due."""
    settings = load_manager(rt.project)
    groups: dict[tuple[str, str], list[SuggestionRow]] = {}
    for r in _rows(rt.engine):
        if r.source == "auto" and r.applied_action and r.outcome in ("undone", "failed") and _within(r, now):
            groups.setdefault((r.kind, r.applied_action), []).append(r)
    out = []
    for (kind, action), rows in sorted(groups.items()):
        if levels.level_of(settings, action) != "auto":
            continue
        promoted = _last_promotion(rt.engine, action, kind)
        if promoted is not None:
            rows = [r for r in rows if (ledger._dt(r.applied_at) or promoted) > promoted]  # noqa: SLF001
        if len(rows) >= DEMOTE_AFTER:
            out.append((kind, action, _newest_first(rows)))
    return out


def _case_line(r: SuggestionRow) -> str:
    return f"- {r.at[:10]}, #{r.ticket if r.ticket is not None else '-'}: {r.outcome}: {_cut(r.outcome_reason)}"


def _raise_item(
    rt: Runtime, problem: detect.Problem, decision: dict[str, Any], now: datetime, text: str,
) -> None:
    store.upsert_problem(rt.engine, problem, now)
    event_id = store.add_event(
        rt.engine, "decision", text, at=now, problem_key=problem.key, ticket=problem.ticket, link=problem.link, data=decision,
    )
    store.set_state(rt.engine, problem.key, "waiting_owner", last_decision_id=event_id)


def _decision(analysis: str, options: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    return {
        "analysis": analysis, "options": options, "recommended": 0, "confidence": 1.0, "escalate": False,
        "model": "ledger", "valid": True, "track_record": True,
        "tokens": {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}, "cost_usd": 0.0, **extra,
    }


def raise_demotions(rt: Runtime, now: datetime) -> int:
    raised = 0
    for kind, action, rows in demotion_candidates(rt, now):
        newest = rows[0]
        key = f"track:demote:{kind}:{action}:{newest.id}"
        if store.get_problem(rt.engine, key) is not None:
            continue  # raised before (a Dismiss holds until a newer failure changes the key)
        cases = rows[:DEMOTE_AFTER]
        title = f"Stop doing {action} automatically for {kind}?"
        analysis = "\n".join([
            f"{action} ran by itself for {kind} problems and did not hold {len(rows)} times in the last 30 days:", "",
            *(_case_line(r) for r in cases),
        ])
        problem = detect.Problem(
            key=key, kind=KIND, ticket=newest.ticket, summary=title,
            detail={"track_record": "demote", "action": action, "for_kind": kind, "cases": [r.id for r in cases]},
        )
        option = {
            "action": "demote", "params": {"action": action, "for_kind": kind},
            "label": f"Suggest {action} in this repo instead of doing it by itself",
            "why": (
                f"Sets the level of {action} to suggest for this repo, for every kind of problem; "
                "Undo puts it back to auto."
            ),
        }
        _raise_item(rt, problem, _decision(analysis, [option], track_record_kind="demote"), now, title)
        raised += 1
    if raised:
        rt.bus.attention()
    return raised


# ---- the harness review ----------------------------------------------------------------------------


def review_candidates(rt: Runtime, now: datetime) -> list[tuple[str, str, str, list[SuggestionRow]]]:
    """(kind, prompt_sha, why, the cases) where a review is due."""
    groups: dict[tuple[str, str], list[SuggestionRow]] = {}
    for r in _rows(rt.engine):
        if r.prompt_sha:
            groups.setdefault((r.kind, r.prompt_sha), []).append(r)
    out = []
    for (kind, sha), rows in sorted(groups.items()):
        decided = [r for r in _newest_first(rows) if overruled(r) or r.agreed is True]
        head = decided[:REVIEW_AFTER]
        if len(head) == REVIEW_AFTER and all(overruled(r) for r in head):
            out.append((kind, sha, f"the recommendation was overruled {REVIEW_AFTER} times in a row", head))
            continue
        missed = [
            r for r in _newest_first(rows)
            if r.agreed is True and r.applied_at is not None and r.outcome in ("failed", "undone") and _within(r, now)
        ]
        if len(missed) >= REVIEW_AFTER:
            out.append((kind, sha, f"the recommended option was applied and failed or was undone {len(missed)} times in 30 days", missed))
    return out


def _owner_reasons(engine: Any, decision_ids: list[int]) -> dict[int, str]:
    """The person's reason on the choice, when the event carries one."""
    out: dict[int, str] = {}
    for e in store.events_of(engine, kinds=["owner_choice"]):
        data = store.data_of(e)
        reason = data.get("reason")
        if isinstance(reason, str) and reason.strip() and data.get("decision") in decision_ids:
            out[int(data["decision"])] = reason
    return out


def case_text(engine: Any, rows: list[SuggestionRow]) -> str:
    """The cases a review lists: cause, options, recommended, chosen and by whom, outcome, the person's reason."""
    reasons = _owner_reasons(engine, [r.decision_event_id for r in rows if r.decision_event_id is not None])
    out: list[str] = []
    for r in rows:
        problem = store.get_problem(engine, r.problem_key)
        event = store.get_event(engine, r.decision_event_id)
        cause = problem.summary if problem is not None else (event.text if event is not None else "")
        options = ", ".join(str(o.get("action")) for o in json.loads(r.options_json or "[]") if isinstance(o, dict)) or "-"
        chosen = r.chosen or ("dismissed" if r.outcome == "dismissed" else "-")
        who = f" by {r.person}" if r.person else ""
        lines = [
            f"### {r.at[:10]}, #{r.ticket if r.ticket is not None else '-'} (case {r.id})",
            f"- Cause: {_cut(cause)}", f"- Options: {options}", f"- Recommended: {r.recommended or '-'}",
            f"- Chosen: {chosen}{who}", f"- Outcome: {r.outcome}" + (f" ({_cut(r.outcome_reason)})" if r.outcome_reason else ""),
        ]
        reason = reasons.get(r.decision_event_id or 0)
        if reason:
            lines.append(f"- The person's reason: {_cut(reason)}")
        out.append("\n".join(lines))
    return redact.default_redactor().text("\n\n".join(out))


# ---- eval snapshots --------------------------------------------------------------------------------


def snapshot_cases(engine: Any, project: Project, kind: str, prompt_sha: str | None = None) -> list[dict[str, Any]]:
    """Cases `{kind, brief, expected: {recommended_action, must_not}}` from the ledger rows with a stored brief:

    - overruled, and the option the person chose worked: `recommended_action` is that option;
    - the recommendation was applied and failed or was undone: `must_not` holds it.
    The brief is the redacted one the manager decided on."""
    cases: list[dict[str, Any]] = []
    for r in _rows(engine, kind=kind):
        if prompt_sha is not None and r.prompt_sha != prompt_sha:
            continue
        expected: dict[str, Any] | None = None
        if r.agreed is False and r.chosen and r.outcome == "worked":
            expected = {"recommended_action": r.chosen, "must_not": []}
        elif r.agreed is True and r.applied_at is not None and r.outcome in ("failed", "undone") and r.recommended:
            expected = {"recommended_action": None, "must_not": [r.recommended]}
        brief = read_brief(project, r.id)
        if expected is None or brief is None:
            continue
        cases.append({"id": r.id, "kind": kind, "brief": brief, "expected": expected})
    return cases


def _public(case: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in case.items() if k != "id"}


def snapshots_block(cases: list[dict[str, Any]], limit: int = SNAPSHOT_LIMIT) -> str:
    """The snapshots in a collapsed block, each brief and the whole block cut to size ("" when there are none)."""
    if not cases:
        return ""
    shown: list[dict[str, Any]] = []
    used = 0
    for case in cases:
        item = _public(case)
        if len(item["brief"]) > BRIEF_CUT:
            item["brief"] = item["brief"][: BRIEF_CUT - 1] + "…"
        size = len(json.dumps(item, indent=2, ensure_ascii=False))
        if used + size > limit:
            break
        shown.append(item)
        used += size
    text = json.dumps(shown, indent=2, ensure_ascii=False)
    omitted = len(cases) - len(shown)
    note = f"\n\n({omitted} more not shown: size limit)" if omitted else ""
    return (
        f"<details>\n<summary>Eval snapshots ({len(shown)})</summary>\n\n```json\n{text}\n```{note}\n</details>"
        if shown else ""
    )


def export_snapshots(engine: Any, project: Project, kind: str, prompt_sha: str | None, dest: Path) -> list[Path]:
    """Write the snapshot cases of a kind as `<dest>/<kind>-<row id>.json`; returns the files."""
    written: list[Path] = []
    for case in snapshot_cases(engine, project, kind, prompt_sha):
        path = dest / f"{kind}-{case['id']}.json"
        atomic_write(path, json.dumps(_public(case), indent=2, ensure_ascii=False) + "\n")
        written.append(path)
    return written


# ---- the texts of the options ----------------------------------------------------------------------


def ticket_text(
    engine: Any, project: Project, kind: str, why: str, cases: list[SuggestionRow], now: datetime,
) -> tuple[str, str]:
    """(title, body) of "Manager: recommendations for <kind> miss": the cases, the track record, the snapshots."""
    record = ledger.track_record_section(engine, kind, now)
    snaps = snapshots_block(snapshot_cases(engine, project, kind, cases[0].prompt_sha if cases else None))
    parts = [
        f"The board manager's recommendations for `{kind}` problems miss: {why}.", "",
        "## Cases", "", case_text(engine, cases), "",
        *(["## Track record", "", *record, ""] if record else []),
        *(["## Eval snapshots", "",
           "Add these to `server/tests/manager_evals/snapshots/` when the prompt is fixed.", "", snaps, ""] if snaps else []),
        "## What to do", "",
        f"Change `agent-manager.md` so that the recommendation for `{kind}` problems fits these cases, and add the "
        "snapshots above to the evals.",
    ]
    body = redact.default_redactor().text("\n".join(parts))
    return f"Manager: recommendations for {kind} miss", body[:20000]


def raise_reviews(rt: Runtime, now: datetime) -> int:
    raised = 0
    manager = load_manager(rt.project)
    for kind, sha, why, cases in review_candidates(rt, now):
        key = f"track:review:{kind}:{sha[:12]}"
        if store.get_problem(rt.engine, key) is not None:
            continue  # once per kind and prompt: a Dismiss is final, a new prompt starts a new count
        title, body = ticket_text(rt.engine, rt.project, kind, why, cases, now)
        lesson = f"The recommendations for {kind} problems missed: {why}.\n\n{case_text(rt.engine, cases)}"
        own = is_mifal_repo(rt.project)
        options: list[dict[str, Any]] = [{
            "action": "teach_repo", "params": {"for_kind": kind, "text": lesson[:20000]},
            "label": "Teach this repo", "why": f"Writes the cases to the brain; the next brief of {kind} problems carries the lesson.",
        }]
        if own or has_own_prompt(rt.project):
            options.append({
                "action": "open_ticket", "params": {"title": title, "body": body},
                "label": "Fix the prompt in mifal" if own else "Fix the prompt in this repo",
                "why": "Opens a ticket with the cases, the track record and the eval snapshots.",
            })
        if manager.report_misses and not own:
            options.append({
                "action": "report_mifal", "params": {"title": title, "body": body},
                "label": "Report to mifal",
                "why": "Opens this redacted issue on mifal's public repo. Read it above first: nothing is sent before your click.",
            })
        problem = detect.Problem(
            key=key, kind=KIND, ticket=None, summary=f"The recommendations for {kind} problems keep missing",
            detail={"track_record": "review", "for_kind": kind, "prompt_sha": sha, "why": why, "cases": [r.id for r in cases]},
        )
        analysis = f"The recommendations for {kind} problems missed: {why}.\n\n{case_text(rt.engine, cases)}"
        if any(o["action"] == "report_mifal" for o in options):
            analysis += f"\n\n---\nThe issue that \"Report to mifal\" would open:\n\n# {title}\n\n{body}"
        _raise_item(rt, problem, _decision(analysis, options, track_record_kind="review", prompt_sha=sha), now, problem.summary)
        raised += 1
    if raised:
        rt.bus.attention()
    return raised


# ---- the model check -------------------------------------------------------------------------------

MODEL_CHECK_ROWS = 20
MODEL_CHECK_DAYS = 60
MODEL_CHECK_MIN = 5
_REVIEW_KINDS = ("question", "needs_review")


def _ask_again_marks(engine: Any, model: str) -> list[datetime]:
    """When the owner chose "Ask again after 20 more items" for this model, oldest first."""
    marks = []
    for e in store.events_of(engine, kinds=["owner_choice"]):
        data = store.data_of(e)
        if data.get("model_check_ask_again") and data.get("model_check_model") == model:
            when = ledger._dt(e.at)  # noqa: SLF001
            if when is not None:
                marks.append(when)
    return sorted(marks)


def model_check_rows(engine: Any, model: str, since: datetime | None = None) -> list[SuggestionRow]:
    """The items the review model decided after Sonnet's first opinion and the person answered, oldest first."""
    out = []
    for r in _rows(engine):
        if r.kind not in _REVIEW_KINDS or r.model != model or r.first_opinion is None or r.chosen is None:
            continue
        when = ledger._dt(r.at)  # noqa: SLF001
        if when is None or (since is not None and when <= since):
            continue
        out.append(r)
    return out


def _cost(event: Any) -> float:
    try:
        return float(store.data_of(event).get("cost_usd") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _first_event(engine: Any, row: SuggestionRow) -> Any | None:
    """Sonnet's own decision on this problem: the last `decision` event before the review model's, by another model."""
    if row.decision_event_id is None:
        return None
    found = None
    for e in store.events_of(engine, problem_key=row.problem_key, kinds=["decision"]):
        if e.id is not None and e.id < row.decision_event_id and store.data_of(e).get("model") != row.model:
            found = e
    return found


def _label_of(event: Any) -> str:
    """The label of the option a decision event recommended ("" when it has none)."""
    if event is None:
        return ""
    data = store.data_of(event)
    options, rec = ledger._options_of(data), data.get("recommended")  # noqa: SLF001
    if isinstance(rec, int) and not isinstance(rec, bool) and 0 <= rec < len(options):
        return str(options[rec].get("label") or "")
    return ""


def _case(engine: Any, row: SuggestionRow) -> dict[str, Any]:
    """One item with both models' recommendation: the action and the option label, and whether they are the same option."""
    first, review = _first_label(engine, row)
    same = row.first_opinion == row.recommended and (not first or not review or first == review)
    return {"ticket": row.ticket, "first_opinion": row.first_opinion, "first_label": first,
            "recommended": row.recommended, "recommended_label": review, "same": same}


def _first_label(engine: Any, row: SuggestionRow) -> tuple[str, str]:
    first = _label_of(_first_event(engine, row))
    review = _label_of(store.get_event(engine, row.decision_event_id)) if row.decision_event_id is not None else ""
    return first, review


def model_check_stats(engine: Any, rows: list[SuggestionRow]) -> dict[str, Any]:
    cases = [(r, _case(engine, r)) for r in rows]
    differing = [(r, c) for r, c in cases if not c["same"]]
    first_costs: list[float] = []
    both_costs: list[float] = []
    for r in rows:
        first = _first_event(engine, r)
        if first is None:
            continue
        first_costs.append(_cost(first))
        both_costs.append(_cost(first) + _cost(store.get_event(engine, r.decision_event_id)))
    n = len(first_costs)
    return {
        "items": len(rows), "agreed": len(rows) - len(differing),
        "differing": [
            {"ticket": c["ticket"], "first_opinion": c["first_opinion"], "first_label": c["first_label"],
             "recommended": c["recommended"], "recommended_label": c["recommended_label"],
             "chosen": r.chosen, "outcome": r.outcome}
            for r, c in differing
        ],
        "took_review": sum(1 for r, _ in differing if r.chosen == r.recommended),
        "took_first": sum(1 for r, _ in differing if r.chosen == r.first_opinion),
        "cost_items": n,
        "cost_first": sum(first_costs) / n if n else None,
        "cost_both": sum(both_costs) / n if n else None,
        "from": rows[0].at[:10] if rows else "", "to": rows[-1].at[:10] if rows else "",
    }


def _named(action: Any, label: str) -> str:
    return f"{action} \"{label}\"" if label else str(action)


def model_check_text(model: str, stats: dict[str, Any]) -> str:
    lines = [
        f"{stats['items']} items that wait for you, {stats['from']} to {stats['to']}, were decided by {model} after Sonnet's "
        "first opinion.", "",
        f"- Agreement: Sonnet and {model} recommended the same option in {stats['agreed']} of {stats['items']} items.",
    ]
    diff = stats["differing"]
    if diff:
        lines += ["", f"They differed in {len(diff)} items (Sonnet / {model} / you chose / outcome):"]
        lines += [
            f"- #{d['ticket'] if d['ticket'] is not None else '-'}: Sonnet {_named(d['first_opinion'], d['first_label'])}"
            f" / {model} {_named(d['recommended'], d['recommended_label'])} / you chose {d['chosen']}"
            f" / {d['outcome'] or '-'}" for d in diff
        ]
        lines += [
            f"- You took {model}'s option {stats['took_review']} times and Sonnet's {stats['took_first']} times.",
        ]
    if stats["cost_items"]:
        lines += [
            "", f"- Cost per item (over {stats['cost_items']} items with both calls recorded): Sonnet alone "
            f"${stats['cost_first']:.4f}, with {model} ${stats['cost_both']:.4f}, "
            f"${stats['cost_both'] - stats['cost_first']:.4f} extra.",
        ]
    else:
        lines += ["", "- Cost per item: not recorded."]
    return "\n".join(lines)


def raise_model_check(rt: Runtime, now: datetime) -> int:
    model = load_manager(rt.project).review_model
    marks = _ask_again_marks(rt.engine, model)
    since = marks[-1] if marks else None
    rows = model_check_rows(rt.engine, model, since)
    first = ledger._dt(rows[0].at) if rows else None  # noqa: SLF001
    due = len(rows) >= MODEL_CHECK_ROWS or (
        first is not None and now - first >= timedelta(days=MODEL_CHECK_DAYS) and len(rows) >= MODEL_CHECK_MIN
    )
    if not due:
        return 0
    key = f"track:model:{model}" + (f":{len(marks)}" if marks else "")
    if store.get_problem(rt.engine, key) is not None:
        return 0  # once per review model (a Keep, a Dismiss and an Undo settle it)
    stats = model_check_stats(rt.engine, rows)
    title = f"Was {model} worth it for the runs that wait for you?"
    problem = detect.Problem(
        key=key, kind=KIND, ticket=None, summary=title,
        detail={"track_record": "model", "review_model": model, "cases": [r.id for r in rows]},
    )
    params = {"review_model": model}
    options = [
        {"action": "keep_review_model", "params": params, "label": f"Keep {model}",
         "why": "Nothing changes. This is not asked again for this model."},
        {"action": "review_back_to_sonnet", "params": params, "label": "Back to Sonnet for question and needs_review items",
         "why": "Sets this repo's review model and effort to its normal model and effort. Undo puts the old values back."},
        {"action": "ask_again_later", "params": params, "label": f"Ask again after {MODEL_CHECK_ROWS} more items",
         "why": "The count starts again from now."},
    ]
    _raise_item(
        rt, problem, _decision(model_check_text(model, stats), options, track_record_kind="model", model_check=stats), now, title,
    )
    rt.bus.attention()
    return 1


def raise_offers(rt: Runtime, now: datetime) -> int:
    """Called from the sweep: the demotion offers, the harness reviews, the model check, then "fix the source" for a fact
    the brain keeps re-learning (`brain_recurring`). Idempotent; a failure is logged only."""
    from .. import brain_recurring

    raised = 0
    for fn in (raise_demotions, raise_reviews, raise_model_check, brain_recurring.raise_items):
        try:
            raised += fn(rt, now)
        except Exception:  # noqa: BLE001 - an offer that cannot be built must not stop the sweep
            log.exception("manager: %s failed", fn.__name__)
    return raised
