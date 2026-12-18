"""The manager's track record turned into two offers to the owner (docs/manager.md, "Learning").

Both are manager items of the kind `track_record`: a problem in the manager store with state `waiting_owner` and one
`decision` event, like the inspector's suggestions. They have the Inbox, the attention list, Telegram, Dismiss and Undo
for free, and they exist because an action at level `auto` never reaches the Inbox. The manager changes no level and
sends nothing itself: a person's click does.

- **Demotion offer**: an action at level `auto` was `undone` or `failed` twice for one kind in 30 days, with no promotion
  of it since: "Stop doing <action> automatically for <kind>?". Approve sets the level to `suggest`.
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


def raise_offers(rt: Runtime, now: datetime) -> int:
    """Called from the sweep: the demotion offers, the harness reviews, then "fix the source" for a fact the brain keeps
    re-learning (`brain_recurring`). Idempotent; a failure is logged only."""
    from .. import brain_recurring

    raised = 0
    for fn in (raise_demotions, raise_reviews, brain_recurring.raise_items):
        try:
            raised += fn(rt, now)
        except Exception:  # noqa: BLE001 - an offer that cannot be built must not stop the sweep
            log.exception("manager: %s failed", fn.__name__)
    return raised
