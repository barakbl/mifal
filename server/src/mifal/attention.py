"""The attention list (#238, docs/attention.md): everything that waits for the owner, across all repos.

`build(hub)` reads only local state (the run index, the merge manager's settings, the release log, the profile, the
runtime status, the brain's counts): no GitHub call. `run.json` is read only for the runs it lists as a question.

`classify_open_pr` is the one rule that splits "In review" into needs review, merging and merge failed. The hub's
counts and this list both use it, so `needs_review + merging + merge_failed == in_review` holds by construction.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any, Literal

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from .runtime.states import is_failed_or_interrupted
from . import merge_manager as mm
from . import blind_pick, merge_hold, risk_diff
from .board import _merge_summary, _stale_merge
from .db import ChallengeRow, IssueRow, RunRow, SettingRow
from .runtime import inspector, integration, killed_outside, never_ask, umbrella_money
from .runtime.runindex import RunIndex, is_review_run, latest_runs
from .schemas import (
    AttentionChallenger,
    AttentionCounts, AttentionItem, AttentionLab, AttentionList, AttentionOption, AttentionPromotion, MergeRules, ModelEffort,
)

if TYPE_CHECKING:
    from .hub import Hub, RepoContext

log = logging.getLogger("mifal.attention")

OpenPr = Literal["needs_review", "merging", "merge_failed"]

_MERGING_STATES = ("merging", "pending", "resolving")
_FAILED_STATES = ("merge_failed", "sha_mismatch")


def repo_link(repo: str, sub: str = "") -> str:
    """The app's route for a repo page (web `repoPath`)."""
    from urllib.parse import quote

    return f"/r/{quote(repo, safe='')}{sub}"


class MergeView:
    """What the merge manager knows about a repo's PRs, read once per repo (settings rows only)."""

    def __init__(self, ctx: RepoContext) -> None:
        self.engine: Engine = ctx.engine
        self.on = mm.enabled(ctx.project)  # off: no marks or merge badges, whatever an earlier merge run left
        self.marks = mm.review_marks(ctx.engine) if self.on else {}
        self.states = mm.merge_states(ctx.engine) if self.on else {}
        self.stages = mm.stage_records(ctx.engine) if self.on else {}
        self.outcomes = mm.outcome_details(ctx.engine) if self.on else {}
        self.viewer = mm.cached_viewer(ctx.engine)  # the account mifal runs as; None until the sync has read it
        self.defaults = mm.global_defaults(ctx.project)
        self._rules: dict[str | None, MergeRules] = {}
        self.risk_mode = mm.get_risk_rules(ctx.engine).mode  # enforce: the merge rules use the stricter level

    def rules(self, workflow_id: str | None) -> MergeRules:
        """The board's rules. `auto_authors` that were never saved default to the GitHub account mifal runs as (cached
        by the sync): with no cached account nobody is trusted, so the PR waits for the owner."""
        if workflow_id not in self._rules:
            self._rules[workflow_id] = mm.get_rules(self.engine, workflow_id or "", self.viewer, self.defaults)
        return self._rules[workflow_id]

    def stage(self, number: int, run_seq: int) -> tuple[str | None, dict[str, Any] | None]:
        """(merge state, stage record) of the task, dropped when a newer run than the stage's exists."""
        state, stage = self.states.get(number), self.stages.get(number)
        if _stale_merge(stage, state, _Seq(run_seq)):
            return None, None
        return state, stage

    def classify(
        self, number: int, run_seq: int, pr: int | None, risk_json: str | None, author: str | None,
        workflow_id: str | None, risk_diff_json: str | None = None,
    ) -> OpenPr:
        """Which bucket a succeeded run with an open PR is in."""
        if not self.on:
            return "needs_review"  # merging is off: nothing merges without the owner
        state, stage = self.stage(number, run_seq)
        if state in _FAILED_STATES:
            return "needs_review" if _held_for_review(stage) else "merge_failed"  # a replaced PR waits for the owner
        if state in _MERGING_STATES or (stage is not None and stage.get("status") == "running"):
            return "merging"
        if mm.mark_matches_run(self.marks.get(number), pr, run_seq):
            return "merging"  # marked: the merge manager merges it
        if state == "needs_review":
            return "needs_review"  # the merge manager holds it (a replaced head, autonomy, risk): its word, not a re-derivation
        rules = self.rules(workflow_id)
        level = _risk_level(risk_json)
        if self.risk_mode == "enforce":
            level = risk_diff.merge_level(_Level(level if risk_json else None), risk_diff.diff_risk_from_json(risk_diff_json), "enforce")
        if rules.levels.get(level, "review") == "auto":  # type: ignore[call-overload]
            if mm.may_auto_merge(rules, author):
                return "merging"
        return "needs_review"


def _held_for_review(stage: dict[str, Any] | None) -> bool:
    """A failed merge stage that ended in "review before merging" (the PR was replaced by a run): the PR waits for the owner."""
    return stage is not None and stage.get("status") == "failed" and stage.get("category") == "review"


class _Seq:
    """`board._stale_merge` takes a row with a `seq`."""

    def __init__(self, seq: int) -> None:
        self.seq = seq


def _risk_level(risk_json: str | None) -> str:
    if not risk_json:
        return "high"  # unknown risk: a person decides
    try:
        data = json.loads(risk_json)
    except ValueError:
        return "high"
    level = data.get("level") if isinstance(data, dict) else None
    return level if isinstance(level, str) else "high"


class _Level:
    """The Planner's level, in the shape `risk_diff.merge_level` reads."""

    def __init__(self, level: str | None) -> None:
        self.level = level


def classify_open_pr(view: MergeView, number: int, run_seq: int, pr: int | None, risk_json: str | None,
                     author: str | None, workflow_id: str | None, risk_diff_json: str | None = None) -> OpenPr:
    return view.classify(number, run_seq, pr, risk_json, author, workflow_id, risk_diff_json)


# ---- the list ------------------------------------------------------------------------------------


def _id(*parts: object) -> str:
    return hashlib.sha256("\x1f".join(str(p) for p in parts).encode("utf-8", errors="replace")).hexdigest()[:12]


def _sort_key(item: AttentionItem) -> tuple[int, str, str]:
    return (0 if item.since else 1, item.since or "", item.id)


def _latest_runs(ctx: RepoContext) -> tuple[dict[int, tuple[RunRow, str | None]], dict[int, IssueRow]]:
    """issue number -> (its latest run, the status the board shows for it), and the open issues by number.

    Same rule as the hub's counts: only runs of the issue's own workflow (or from before workflows), a finished
    verify run is not a task state, and a withdrawn feedback run was never the ticket's latest."""
    with Session(ctx.engine) as s:
        issues = {i.number: i for i in s.exec(select(IssueRow).where(IssueRow.state == "open")).all()}
        rows = s.exec(
            select(RunRow).where(col(RunRow.issue_number).is_not(None), RunRow.kind != "verify")
        ).all()
    latest = {
        n: (r, "waiting" if is_review_run(r.status, r.started_at) else r.status)
        for n, r in latest_runs(rows, issues).items()
    }
    return latest, issues


def _hold_facts(view: MergeView, ctx: RepoContext, number: int, run: RunRow, stage: dict[str, Any] | None) -> merge_hold.HoldFacts:
    detail = str((view.outcomes.get(number) or {}).get("detail") or "")
    return merge_hold.hold_facts(ctx.project, ctx.engine, number, run.seq, run.pr_number, stage, detail)


def _hold_text(view: MergeView, ctx: RepoContext, number: int, run: RunRow, stage: dict[str, Any] | None, fallback: str) -> str:
    """The real reason a PR waits for the owner (the stage's summary, the replacing run, its reviews and CI, what is
    stacked behind it); `fallback` only when nothing more is known."""
    if not view.on:
        return fallback
    return merge_hold.text(_hold_facts(view, ctx, number, run, stage), fallback)


def _deaths(ctx: RepoContext) -> list[Any]:
    """The agents of this repo that were stopped from outside (#1490), marked with the repo's id."""
    from dataclasses import replace

    return [replace(d, repo=ctx.id) for d in killed_outside.load(ctx.project.mifal_dir / "runtime")]


def _ticket_items(ctx: RepoContext, name: str, grouped: set[tuple[str, str, int]] | None = None) -> list[AttentionItem]:
    """`grouped`: (repo, ticket, seq) of the runs that failed inside an "agents stopped from outside" card (#1490); they get no
    "run failed" card of their own. None: read this repo's own deaths."""
    if grouped is None:
        grouped = killed_outside.grouped_runs(_deaths(ctx))
    own_deaths = _deaths(ctx)
    latest, issues = _latest_runs(ctx)
    view = MergeView(ctx)
    index = RunIndex(ctx.project, ctx.engine)
    out: list[AttentionItem] = []
    for number, (run, status) in latest.items():
        issue = issues[number]
        wf = issue.workflow_id or run.workflow_id
        base: dict[str, Any] = dict(
            repo=ctx.id, repo_name=name, workflow=wf, issue_number=number, title=issue.title, run_seq=run.seq,
        )
        run_link = repo_link(ctx.id, f"/runs/{run.ticket}/{run.seq}")
        board_link = repo_link(ctx.id, f"/w/{wf}" if wf else "")
        if run.status == "running" or run.status == "waiting":  # #713: hosts an agent asked for (a live hold, or the run parked on them)
            web_item = _web_item(index, run, base, run_link)
            if web_item is not None:
                out.append(web_item)
        never_asks = integration.is_autonomous(ctx.engine, number)  # an autonomous umbrella asks nobody (docs/autonomous-umbrella.md)
        if (run.status == "running" or run.status == "waiting") and not never_asks:  # #1405: a long step asks for more time
            time_item = _time_item(index, run, base, run_link)
            if time_item is not None:
                out.append(time_item)
        if status == "waiting":
            if run.status != "waiting" or run.wait_reason == "usage_limit" or run.kind == "umbrella":
                continue  # (the parked umbrella inspector asks nothing: its suggestions are manager items) a continuing run after an answer, or paused by the Claude limit: nothing waits for the owner now
            question = _question(index, run, base, run_link)
            if question is not None:
                out.append(question)
        elif is_failed_or_interrupted(status) and (ctx.id, run.ticket, run.seq) in grouped:
            continue  # one card says it for all the agents that were stopped together
        elif (status == "failed" and never_asks and run.kind == "issue" and run.error_reason not in never_ask.KEPT
              and integration.umbrella_of_sub(ctx.engine, number) is not None):
            continue  # a ticket of an autonomous umbrella: a second try follows, then it is set aside (no card, not "Failed"); the rest keeps its card
        elif is_failed_or_interrupted(status):
            what = "failed" if status == "failed" else "was interrupted and not resumed"
            reason = (run.error_reason or "").strip()
            if reason == "killed_outside":  # #1490: in words, with the command that probably did it
                reason = killed_outside.failure_text(own_deaths, run.ticket, run.seq)
            out.append(AttentionItem(
                id=_id("run_failed", ctx.id, number, run.seq), kind="run_failed", since=run.finished_at or run.started_at,
                summary=f"Run {run.seq} {what}" + (f": {reason}" if reason else ""),
                action="retry_run", link=run_link, **base,
            ))
        elif status == "succeeded" and run.pr_number is not None:
            bucket = view.classify(number, run.seq, run.pr_number, run.risk_json, issue.author, issue.workflow_id,
                                   run.risk_diff_json)
            _, stage = view.stage(number, run.seq)
            if bucket == "merge_failed":
                state = view.states.get(number)
                n = stage.get("n") if stage else None
                since = (stage or {}).get("finished_at") or run.finished_at
                summary = _merge_summary(stage, state) or f"The merge of PR #{run.pr_number} failed"
                behind = merge_hold.stacked_text(_hold_facts(view, ctx, number, run, stage).stacked)
                out.append(AttentionItem(
                    id=_id("merge_failed", ctx.id, number, n if n is not None else run.seq), kind="merge_failed",
                    since=since, summary=f"{summary} {behind}" if behind else summary,
                    action="retry_merge", link=board_link, **base,
                ))
            elif bucket == "needs_review":
                head = (stage or {}).get("head") or ""
                fallback = (f"PR #{run.pr_number} waits for you to mark it reviewed" if view.on
                            else f"PR #{run.pr_number} waits for you: merging is off")
                since = (stage or {}).get("finished_at") if _held_for_review(stage) else None
                out.append(AttentionItem(
                    id=_id("needs_review", ctx.id, number, run.pr_number, run.seq, head), kind="needs_review",
                    since=since or run.finished_at, summary=_hold_text(view, ctx, number, run, stage, fallback),
                    action="mark_reviewed", link=board_link, **base,
                ))
    return out


def _umbrella_items(ctx: RepoContext, name: str) -> list[AttentionItem]:
    """An integrated umbrella whose final stage is stuck waits for the owner (reset the fix rounds, or take over). So does an
    autonomous umbrella that reached its limit (#1529: nothing new starts) or whose contract can't open its tickets."""
    from .runtime import umbrella_contract, umbrella_gate

    why: dict[int, tuple[str, str]] = {}  # umbrella -> (what changes the id, the text)
    turn: set[int] = set()  # autonomous umbrellas whose gate ended: the owner's turn (#1532)
    for n in integration.integrated_umbrellas(ctx.engine):
        st = integration.state(ctx.engine, n)
        if st.get("phase") == "stuck":
            failure = str(st.get("failure") or "").strip()
            why[n] = (failure, f"Umbrella #{n} is stuck" + (f": {failure}" if failure else ""))
        elif st.get("autonomous") is True and st.get("phase") == "your_turn":
            end = umbrella_gate.read(ctx.engine, n).get("end") or {}
            why[n] = (str(end.get("at") or ""), f"Umbrella #{n} is ready for you: {end.get('summary') or 'the gate ended'}"
                      + (" (the limit was reached)" if end.get("reason") == "limit" else ""))
            turn.add(n)
        elif st.get("autonomous") is True and st.get("phase") != "done":
            lvl = umbrella_money.level(ctx.engine, n)
            blocked = str(umbrella_contract.read(ctx.engine, n).get("blocked") or "").strip()
            if lvl.name == "all" and lvl.limit:
                text = f"Umbrella #{n} reached its limit: ${lvl.spent:.2f} of ${lvl.limit:g}. Nothing new starts"
                why[n] = (f"limit{lvl.limit:g}", text)
            elif blocked:
                why[n] = (blocked, f"Umbrella #{n}: {blocked}")
    if not why:
        return []
    with Session(ctx.engine) as s:
        issues = {n: s.get(IssueRow, n) for n in why}
    out: list[AttentionItem] = []
    for number, (cause, text) in why.items():
        issue = issues[number]
        run = ctx.runtime.index.latest_for_issue(number) if ctx.runtime is not None else None
        if ctx.runtime is not None and umbrella_money.is_autonomous(ctx.engine, number):
            run = inspector.run_of(ctx.runtime, number) or run  # its page is its own run, not the latest gate review (#1535)
        wf = issue.workflow_id if issue is not None else None
        link = repo_link(ctx.id, f"/runs/{run.ticket}/{run.seq}") if run is not None else repo_link(ctx.id, f"/w/{wf}" if wf else "")
        out.append(AttentionItem(
            id=_id("umbrella_turn" if number in turn else "umbrella_stuck", ctx.id, number, hashlib.sha1(cause.encode()).hexdigest()[:8]),
            kind="umbrella_turn" if number in turn else "umbrella_stuck",
            repo=ctx.id, repo_name=name, workflow=wf, issue_number=number, title=issue.title if issue is not None else "",
            run_seq=run.seq if run is not None else None, summary=text, action="open_board", link=link,
        ))
    return out


def _author_ok_items(ctx: RepoContext, name: str) -> list[AttentionItem]:
    """A start label stands on another author's ticket and the owner has not said OK: the card says so on the board
    (the same condition as `awaiting_ok` there); the item is gone once the OK exists or the label is removed."""
    from . import ticket_ok
    from .runtime.labels import trigger_label

    rt = ctx.runtime
    if rt is None:
        return []
    viewer = ticket_ok.cached_viewer(rt)
    confirmed = ticket_ok.confirmed_numbers(ctx.engine)
    with Session(ctx.engine) as s:
        issues = list(s.exec(select(IssueRow).where(IssueRow.state == "open")))
    out: list[AttentionItem] = []
    by_number = {i.number: i for i in issues}
    for issue in issues:
        parent = by_number.get(issue.parent) if issue.parent else None
        if issue.workflow_id is None and parent is not None and parent.workflow_id is not None:
            # a sub-ticket that the start label of a tracking umbrella left waiting: it has no label and no workflow
            if rt.index.latest_for_issue(issue.number) is None and ticket_ok.waiting_sub(issue, parent, viewer, confirmed):
                out.append(AttentionItem(
                    id=_id("author_ok", ctx.id, issue.number), kind="author_ok", repo=ctx.id, repo_name=name,
                    workflow=parent.workflow_id, issue_number=issue.number, title=issue.title, since=None,
                    summary=f"#{issue.number} is waiting for your OK: another author wrote it",
                    action="open_board", link=repo_link(ctx.id, f"/w/{parent.workflow_id}"),
                ))
            continue
        wf = issue.workflow_id
        if wf is None:
            continue
        try:
            _, version = rt.load_active(wf)
        except Exception:  # noqa: BLE001 - an inactive or missing workflow has no Ready column
            continue
        try:
            labels = json.loads(issue.labels_json)
        except ValueError:
            continue
        if trigger_label(version.graph) not in labels:
            continue
        if rt.index.latest_for_issue(issue.number) is not None:
            continue
        subs = [i for i in issues if i.parent == issue.number] if issue.umbrella else []
        if not ticket_ok.awaiting(issue, viewer, confirmed, subs):
            continue
        out.append(AttentionItem(
            id=_id("author_ok", ctx.id, issue.number), kind="author_ok", repo=ctx.id, repo_name=name, workflow=wf,
            issue_number=issue.number, title=issue.title, since=issue.ready_since.isoformat() if issue.ready_since else None,
            summary=f"#{issue.number} is waiting for your OK: another author wrote it",
            action="open_board", link=repo_link(ctx.id, f"/w/{wf}"),
        ))
    return out


def _design_check_items(ctx: RepoContext, name: str) -> list[AttentionItem]:
    """#1268: one item per design umbrella that closed without its design check because the check could not run (its
    state says `unavailable` with `inbox`); a later check that ran replaces the state, and the item is gone."""
    from . import design_acceptance

    with Session(ctx.engine) as s:
        rows = list(s.exec(select(SettingRow).where(col(SettingRow.key).like("design_acceptance:%"))))
    out: list[AttentionItem] = []
    for row in rows:
        try:
            data = json.loads(row.value_json)
            number = int(row.key.split(":", 1)[1])
        except (ValueError, IndexError):
            continue
        if not isinstance(data, dict) or data.get("status") != design_acceptance.UNAVAILABLE or not data.get("inbox"):
            continue
        with Session(ctx.engine) as s:
            issue = s.get(IssueRow, number)
        wf = issue.workflow_id if issue is not None else None
        reason = " ".join(str(data.get("note") or "unknown reason").split())[:300]
        out.append(AttentionItem(
            id=_id("design_check", ctx.id, number, data.get("round")), kind="design_check",
            repo=ctx.id, repo_name=name, workflow=wf, issue_number=number, title=issue.title if issue is not None else "",
            summary=f"Umbrella #{number} closed without its design check: {reason}. Next: fix it, then `mifal issue check-design {number}`.",
            action="open_board", link=repo_link(ctx.id, f"/w/{wf}" if wf else ""),
        ))
    return out


def _tip_compare_items(ctx: RepoContext, name: str) -> list[AttentionItem]:
    """#1309: one item when the repo's effort comparison (#1308) has 40 finished runs in each hard group. Once per
    comparison: dismissing it (`tip_compare.dismiss`) keeps it away."""
    from . import tip_compare

    state = tip_compare.state(ctx.engine)
    if state.get("dismissed_at") or not tip_compare.ready(ctx, state):
        return []
    return [AttentionItem(
        id=_id("tip_compare", ctx.id), kind="tip_compare", repo=ctx.id, repo_name=name, action="open_board",
        title="Effort comparison", summary="The effort comparison has enough runs: look at the result.",
        link=f"/dashboard?repo={ctx.id}#model-tips",
    )]


def _time_item(index: RunIndex, run: RunRow, base: dict[str, Any], link: str) -> AttentionItem | None:
    """#1405: a step that asks for more time: a live question (the agent keeps working), or the run parked at "More time"."""
    try:
        record = index.load(run.ticket, run.seq)
    except (FileNotFoundError, ValueError):
        return None
    asked = next((st for st in record.step_time.values() if st.ask is not None), None)
    waiting = next((
        s for s in record.steps if s.status == "waiting" and s.review is not None and s.review.kind == "more_time"
    ), None)
    if run.status == "waiting" and waiting is None:
        return None
    if run.status == "running" and asked is None:
        return None
    if waiting is not None:
        since, key, summary = record.waiting_since or run.started_at, waiting.id, f"Run {run.seq}: a step used its time and waits for you"
    else:
        assert asked is not None and asked.ask is not None
        since, key = asked.ask.asked_at or run.started_at, asked.step_id
        summary = f"Run {run.seq}: a step is near its time limit and may need more time"
    return AttentionItem(
        id=_id("more_time", base["repo"], base["issue_number"], run.seq, key), kind="more_time", since=since,
        summary=summary, action="more_time", link=link, **base,
    )


def _web_item(index: RunIndex, run: RunRow, base: dict[str, Any], link: str) -> AttentionItem | None:
    """#713: one item for the run's open web access requests. The id carries the open hosts, so a new host is a new item."""
    try:
        record = index.load(run.ticket, run.seq)
    except (FileNotFoundError, ValueError):
        return None
    asked = [q for q in record.web_requests if q.status == "open"]
    if not asked:
        return None
    if run.status == "waiting":  # only the parked "Web access" step is answered here; plan hosts are on the plan screen
        step = next((s for s in record.steps if s.id == record.waiting_step), None)
        if step is None or step.review is None or step.review.kind != "web_access":
            return None
    hosts = sorted({q.host for q in asked})
    shown = ", ".join(hosts[:3]) + (f" and {len(hosts) - 3} more" if len(hosts) > 3 else "")
    return AttentionItem(
        id=_id("web_access", base["repo"], base["issue_number"], run.seq, hashlib.sha1(",".join(hosts).encode()).hexdigest()[:8]),
        kind="web_access", since=min((q.created_at for q in asked if q.created_at), default=run.started_at),
        summary=f"Run {run.seq}: the agent asks to read {shown}", action="allow_host", link=link, **base,
    )


#: What the owner is asked to do at each kind of User review step (never the internal kind name).
_REVIEW_PHRASE: dict[str, str] = {
    "questions": "answer the agent's questions",
    "verify": "check the result",
    "approval": "approve or reject",
    "ticket_changed": "the ticket changed; decide how to go on",
    "text_changed": "the text of another author's ticket changed after your OK; go on with the new text, the old text, or stop",
    "overlap": "this ticket overlaps another; decide how to go on",
    "studio": "review the design",
    "net": "review the safety net",
    "not_done": "the agent says it is not done; decide how to go on",
    "screenshots": "the design screenshots could not be taken; install the tools or accept without them",
    "no_change": "the Coder changed nothing for the findings; accept them, ask again, say the ticket changed, or stop",
}


def _question(index: RunIndex, run: RunRow, base: dict[str, Any], link: str) -> AttentionItem | None:
    """A run that waits in a User review step: a question, or an environment problem. None for a parked web access
    step: its item is the `web_access` one."""
    step_id: str | None = None
    since: str | None = run.started_at
    kind: Literal["question", "environment"] = "question"
    summary = f"Run {run.seq} waits for your answer"
    questions: list[Any] = []
    look_at_picks = False
    try:
        record = index.load(run.ticket, run.seq)
    except (FileNotFoundError, ValueError):
        record = None
    if record is not None:
        step_id = record.waiting_step
        since = record.waiting_since or since
        step = next((s for s in record.steps if s.id == step_id), None)
        if step is not None:
            review_kind = step.review.kind if step.review is not None else None
            if review_kind == "questions" and step.review is not None:
                shown = blind_pick.redact_review(step.review, page=False) or step.review  # #1473: no pick before the owner's
                questions = list(shown.question_items)  # #1474: the Inbox shows them
                if step.review.picks is not None and step.review.picks.state == "compare":
                    look_at_picks = True
            if review_kind in ("web_access", "more_time"):
                return None
            if step.node_name == "Environment problem" or review_kind == "environment":
                kind = "environment"
                summary = f"Run {run.seq} cannot run: environment problem"
            else:
                phrase = _REVIEW_PHRASE.get(review_kind or "")
                summary = f'Run {run.seq} waits for you at "{step.node_name}"' + (f": {phrase}" if phrase else "")
                if look_at_picks:  # #1473: the first picks are kept; the run waits for the second screen
                    summary = f"Run {run.seq}: Look at mifal's picks"
    return AttentionItem(
        id=_id(kind, base["repo"], base["issue_number"], run.seq, step_id), kind=kind, since=since, summary=summary,
        action="answer" if kind == "question" else "fix_environment", link=link, questions=questions, **base,
    )


def _prod_items(ctx: RepoContext, name: str) -> list[AttentionItem]:
    from .prod import ProdService

    out: list[AttentionItem] = []
    link = repo_link(ctx.id, "/settings")
    base: dict[str, Any] = dict(repo=ctx.id, repo_name=name)
    # the release log is a JSON file under `runtime/`; the deploy script is never run for this
    release = next((r for r in ProdService(ctx.project).history() if r.action != "dry_run"), None)
    if release is not None and release.result == "failed":
        out.append(AttentionItem(
            id=_id("prod", ctx.id, release.at), kind="prod", since=release.at, action="fix_deploy", link=link,
            summary=f"Production {release.action} failed" + (f": {release.summary}" if release.summary else ""),
            **base,
        ))
    with Session(ctx.engine) as s:
        verify = s.exec(
            select(RunRow).where(RunRow.kind == "verify").order_by(col(RunRow.created_at).desc(), col(RunRow.id).desc())
        ).first()
        title = ""
        if verify is not None and verify.status == "failed" and verify.issue_number is not None:
            issue = s.get(IssueRow, verify.issue_number)
            title = issue.title if issue is not None else ""
    if verify is not None and verify.status == "failed":
        reason = (verify.error_reason or "").strip()
        out.append(AttentionItem(
            id=_id("prod", ctx.id, "verify", verify.ticket, verify.seq), kind="prod",
            since=verify.finished_at or verify.started_at, action="fix_deploy",
            link=repo_link(ctx.id, f"/runs/{verify.ticket}/{verify.seq}"), issue_number=verify.issue_number,
            title=title, run_seq=verify.seq, workflow=verify.workflow_id,
            summary="Production verify failed" + (f": {reason}" if reason else ""), **base,
        ))
    return out


def _part_without_checks(rows: list[Any]) -> bool:
    """A part (not loose scripts) has no tests, or no lint, typecheck or test command at all."""
    by_part: dict[tuple[str, str], list[Any]] = {}
    for r in rows:
        by_part.setdefault((r.part, r.language), []).append(r)
    return any(
        not mine[0].loose and (all(r.source == "none" for r in mine) or any(r.kind == "test" and r.source == "none" for r in mine))
        for mine in by_part.values()
    )


def _setup_items(ctx: RepoContext, name: str) -> list[AttentionItem]:
    from . import profile as profile_mod

    out: list[AttentionItem] = []
    link = repo_link(ctx.id, "/settings")

    def add(reason: str, summary: str, to: str | None = None, action: str = "fix_setup") -> None:
        out.append(AttentionItem(
            id=_id("setup", ctx.id, reason), kind="setup", repo=ctx.id, repo_name=name, summary=summary,
            action=action, link=to or link,  # type: ignore[arg-type]
        ))

    status = ctx.runtime.status() if ctx.runtime is not None else None
    if status is not None:
        if status.needs_setup:
            add("needs_setup", "Setup needed: " + ", ".join(status.needs_setup))
        if status.sync_error:
            add("sync_error", f"Sync stopped on an error: {status.sync_error}")
    profile = profile_mod.load_profile(ctx.project)
    if profile is None or profile.verified_at is None:
        add("profile", "mifal hasn't verified how to run this repo yet")
    if profile is not None:
        notice = profile.coverage_notice
        if notice is not None and not notice.dismissed and notice.notes:
            # #1488: a part with code but no tests or no check gets a button that looks at the repo again (explore `verify`)
            again = "verify_repo" if _part_without_checks(profile.parts) else "fix_setup"
            add(notice.id, "Check coverage: " + "; ".join(notice.notes), repo_link(ctx.id, "/knowledge"), again)
        for update in profile.pending_check_updates:
            add(f"check_update:{update.id}", f"You edited the {update.kind} check ({update.path}): "
                "the new version covers every part of the repo. Review the diff and accept it, or keep yours",
                repo_link(ctx.id, "/knowledge"))
    return out


def _base_items(ctx: RepoContext, name: str) -> list[AttentionItem]:
    """Red `main` that nothing is going to fix by itself: the run is complete and the reruns are used (or off). Local
    state only (the board's snapshot of the base)."""
    from . import base_health

    health = base_health.snapshot(ctx.engine)
    if health is None or health.state != "red" or not health.paused or not health.settled:
        return []
    what = ", ".join(health.failed_tests[:5]) or ", ".join(health.checks_failed) or "a check"
    return [AttentionItem(
        id=_id("base_red", ctx.id, health.sha), kind="base_red", repo=ctx.id, repo_name=name, action="rerun_base",
        title=f"main is red at {health.short_sha}", link=repo_link(ctx.id, ""),
        summary=f"main is red at {health.short_sha}: {what}; merging is paused",
    )]


def _flaky_env_items(ctx: RepoContext, name: str) -> list[AttentionItem]:
    """The one notice of the flaky guard (#615): a mass of flakes (or a burst of fix tickets) looked like an environment
    problem. One item, updated (not repeated) when it trips again within an hour."""
    from . import flaky_guard

    note = flaky_guard.current_notice(ctx.engine)
    if note is None:
        return []
    return [AttentionItem(
        id=_id("flaky_env", ctx.id, note["id"]), kind="environment", repo=ctx.id, repo_name=name, action="check_machine",
        title="Tests failed in bulk: check the machine", summary=str(note.get("text") or ""),
        link=repo_link(ctx.id, "/settings"), since=note.get("at"),
    )]


def _base_red_items(ctx: RepoContext, name: str) -> list[AttentionItem]:
    """One item while a base commit is really red (#383): its tests failed twice on it. The ticket is on the board."""
    from . import base_red

    red = base_red.current(ctx.engine)
    if red is None:
        return []
    sha, ids = red
    n = base_red.ticket_for(ctx.engine, ids)
    tests = f"{len(ids)} test{'s' if len(ids) != 1 else ''}"
    if n:
        title = f"Fix ticket #{n} for red main"
        summary = (f"{tests} fail on main ({sha[:7]}). Ticket #{n} is open and mifal works on it; "
                   "you don't need to do anything unless it stalls.")
        link = repo_link(ctx.id, f"?issue={n}")
    else:
        title = "Fix for red main"
        summary = f"{tests} fail on main ({sha[:7]}). mifal opens a ticket for it; you don't need to do anything."
        link = repo_link(ctx.id)
    return [AttentionItem(
        id=_id("base_red_ticket", ctx.id, sha), kind="base_red", repo=ctx.id, repo_name=name, action="open_board",
        issue_number=n, title=title, summary=summary, link=link,
    )]


def _promotion(ctx: RepoContext, row: Any, options: list[Any]) -> AttentionPromotion | None:
    """"Always do this automatically for <kind>?" when the owner picked the same action three times (runtime/manager/learn.py)."""
    from .runtime.manager import learn

    try:
        offer = learn.promotion_for(ctx, row, [o for o in options if isinstance(o, dict)])
    except Exception:  # noqa: BLE001 - the offer is a nicety: the item must still be listed
        log.exception("manager: cannot tell the promotion offer of %s", row.key)
        return None
    if offer is None:
        return None
    return AttentionPromotion(action=offer.action, label=offer.label, kind=offer.kind, count=offer.count, text=offer.text)


def _lines_of(option: dict[str, Any], key: str) -> list[str]:
    value = option.get(key)
    return [str(x) for x in value if isinstance(x, str)] if isinstance(value, list) else []


def _forecast_of(options: list[Any], recommended: Any) -> str | None:
    """"Expect within 20 min: <sign>" from the recommended option's `expect`, or None."""
    if not isinstance(recommended, int) or isinstance(recommended, bool) or not 0 <= recommended < len(options):
        return None
    option = options[recommended]
    expect = option.get("expect") if isinstance(option, dict) else None
    within = expect.get("within_min") if isinstance(expect, dict) else None
    if not isinstance(within, int) or isinstance(within, bool) or within < 1:
        return None
    sign = str(expect.get("sign") or "").strip()
    return f"Expect within {within} min" + (f": {sign}" if sign else "")


def _draft_of(option: dict[str, Any]) -> str | None:
    params = option.get("params")
    text = params.get("text") if isinstance(params, dict) else None
    return text if option.get("action") == "answer" and isinstance(text, str) and text.strip() else None


def _note_of(option: dict[str, Any]) -> str | None:
    """The note a `send_back` option carries: the card's note box starts from it."""
    params = option.get("params")
    note = params.get("note") if isinstance(params, dict) else None
    return note if option.get("action") == "send_back" and isinstance(note, str) and note.strip() else None


def _stub_reason_text(resolution: str) -> str:
    """The clause after "waited on #N,": "closed without merging" only for a closed ticket (runtime/stubs.py `_orphan` reasons)."""
    r = (resolution or "").strip()
    if r.endswith("does not exist"):
        return "which does not exist"
    if r.endswith("is the stub's own ticket"):
        return "which is the ticket that holds the stand-in itself"
    if "closed" in r:
        return "which was closed without merging"
    return f"which will not merge ({r})" if r else "which will not merge"


def _stub_items(ctx: RepoContext, name: str) -> list[AttentionItem]:
    """Issue #651: a stub whose ticket was closed without merging waits for the owner: turn it into a ticket, re-point
    it or drop it. One item per stub, listed on the owner ticket."""
    from .db import StubRow

    with Session(ctx.engine) as s:
        rows = list(s.exec(select(StubRow).where(StubRow.status == "orphaned").order_by(col(StubRow.id))).all())
        if not rows:
            return []
        issues = {i.number: i for i in s.exec(select(IssueRow)).all()}
    out: list[AttentionItem] = []
    for row in rows:
        owner = int(row.run_ticket) if row.run_ticket.isdigit() else None
        issue = issues.get(owner) if owner is not None else None
        where = f"{row.file}:{row.line}" if row.line else row.file
        out.append(AttentionItem(
            id=_id("stub", row.id, row.waits_on), kind="stub", repo=ctx.id, repo_name=name,
            workflow=issue.workflow_id if issue is not None else None, issue_number=owner,
            title=issue.title if issue is not None else "", run_seq=row.run_seq,
            summary=f"`{where}` waited on #{row.waits_on}, {_stub_reason_text(row.resolution)}. The stand-in: {row.what}",
            action="stub_orphaned", link=repo_link(ctx.id, f"/runs/{row.run_ticket}/{row.run_seq}"),
            problem_key=f"stub:{row.id}",
            options=[
                AttentionOption(index=0, label="Turn into a ticket", action="stub_ticket",
                                why="A follow-up ticket in Backlog on the owner's board", recommended=True),
                AttentionOption(index=1, label="Re-point", action="stub_repoint", why="Wait on another ticket"),
                AttentionOption(index=2, label="Drop", action="stub_drop", why="The stand-in is fine as it is"),
            ],
        ))
    return out


def _card_titles(ctx: RepoContext) -> dict[str, str]:
    """The titles of the repo's notes, for the title of a brain card (#1288); `{}` when the vault or the index is not there."""
    from . import challenger_texts
    from .api import brain_routes

    try:
        return challenger_texts.note_titles(brain_routes.vault_of(ctx), brain_routes.repo_name(ctx))
    except Exception:  # noqa: BLE001 - the stored title shows instead
        return {}


def _card_look(ctx: RepoContext, row: Any, now: datetime, titles: dict[str, str] | None = None) -> AttentionChallenger:
    """What the Inbox draws of a card: its question, claim, evidence and cost, and the cases of an owner card."""
    from . import challenger_texts, challenges

    try:
        evidence = json.loads(row.evidence_json or "[]")
    except ValueError:
        evidence = []
    tickets: list[str] = []
    recent = 0
    if row.target == "owner":
        since = (now - timedelta(days=30)).isoformat()
        for case in challenges.cases_of(ctx.engine, row.id or 0):
            if case.at >= since:
                recent += 1
            ticket = case.run_ref.split("/", 1)[0]
            if ticket and ticket not in tickets:
                tickets.append(ticket)
    return AttentionChallenger(
        look="owner" if row.target == "owner" else "your_call", challenge_id=row.id, target=row.target, title=challenger_texts.shown_title(row, titles),
        claim=row.claim, evidence_level=row.evidence_level, evidence_count=len(evidence) if isinstance(evidence, list) else 0,
        cost_amount=row.cost_amount, cost_unit=row.cost_unit, cases=tickets[:6], case_count=recent,
    )


def _challenge_items(ctx: RepoContext, name: str) -> list[AttentionItem]:
    """#1208: the Challenger's cards that wait for the owner: `your_call`, and an owner card that is not closed. One
    item per card; nothing while the toggle `mifal-1204-challenger` is off."""
    from . import challenge_effects, challenger_texts, challenges, fact_checks

    if not challenges.enabled(ctx.project.home):
        return []
    now = datetime.now(timezone.utc)
    titles = _card_titles(ctx)

    def shown(row: Any) -> str:
        return challenger_texts.shown_title(row, titles)

    items = [
        AttentionItem(
            id=_id("challenge", ctx.id, row.id), kind="challenge", repo=ctx.id, repo_name=name,
            summary=f"{shown(row)} (mifal challenger show {row.id})", since=row.created_at or None,
            action="review_challenge", link=repo_link(ctx.id, "/challenger"), challenger=_card_look(ctx, row, now, titles),
        )
        for row in challenges.attention_cards(ctx.engine)
    ]
    # #1264: one item per card with open requests (a web page or more budget), which opens the card's page
    from .runtime import challenger_requests

    for row, n in challenger_requests.cards_with_open_requests(ctx.engine):
        look = _card_look(ctx, row, now, titles).model_copy(update={"look": "requests", "request_count": n})
        items.append(AttentionItem(
            id=_id("challenge_requests", ctx.id, row.id), kind="challenge", repo=ctx.id, repo_name=name,
            summary=f"The Challenger asks for {n} thing{'s' if n != 1 else ''}: {row.title} (mifal challenger show {row.id})",
            since=row.updated_at or row.created_at or None, action="review_challenge",
            link=repo_link(ctx.id, f"/challenger/{row.id}"), challenger=look,
        ))
    # #1219: a change that did not work is offered for Undo until the owner takes it back
    for eff, row in challenge_effects.offered(ctx.engine):
        look = _card_look(ctx, row, now, titles).model_copy(update={"look": "did_not_work"})
        items.append(AttentionItem(
            id=_id("challenge_undo", ctx.id, row.id), kind="challenge", repo=ctx.id, repo_name=name,
            summary=f"Did not work: {shown(row)}. Mark as undone: mifal challenger undo {row.id}", since=eff.undo_offered_at,
            action="review_challenge", link=repo_link(ctx.id, "/challenger"), challenger=look,
        ))
    # #1265: a fact check the Challenger wrote waits for the owner's answer; the item opens the card's page
    for check in fact_checks.list_checks(ctx.engine):
        if check.subject_kind != "challenge" or not check.subject.isdigit() or fact_checks.effective_approval(check) != "waiting":
            continue
        with Session(ctx.engine) as db:
            card = db.get(ChallengeRow, int(check.subject))
        if card is None or card.state == "closed":
            continue
        look = _card_look(ctx, card, now, titles).model_copy(update={"look": "fact_check_approval", "action_id": check.id})
        items.append(AttentionItem(
            id=_id("fact_check", ctx.id, check.id), kind="challenge", repo=ctx.id, repo_name=name,
            summary=f"A fact check waits for your answer: {check.proves or shown(card)}", since=check.created_at or None,
            action="review_challenge", link=repo_link(ctx.id, f"/challenger/{card.id}"), challenger=look,
        ))
    return items


def _challenger_action_items(ctx: RepoContext, name: str) -> list[AttentionItem]:
    """#1217: a notice for each thing the Challenger did itself in the last 7 days and nobody undid ("The Challenger retired
    a note"), with Undo. Nothing while the toggle `mifal-1204-challenger` is off."""
    from . import challenger_actions, challenges

    if not challenges.enabled(ctx.project.home):
        return []
    return [
        AttentionItem(
            id=_id("challenger_action", ctx.id, a["id"]), kind="challenger_action", repo=ctx.id, repo_name=name,
            summary=f"The Challenger {challenger_actions.verb(a['action'])}: {a['title'] or a['note']}", since=a["at"] or None,
            action="undo_challenger_action", link=repo_link(ctx.id, "/challenger"),
            challenger=AttentionChallenger(
                look="retired_note", challenge_id=a["challenge_id"], action_id=a["id"], title=a["title"] or a["note"],
                why=a["why"], undo_until=a["undo_until"],
            ),
        )
        for a in challenger_actions.inbox_actions(ctx.engine, datetime.now(timezone.utc))
    ]


def _lab_items(ctx: RepoContext, name: str) -> list[AttentionItem]:
    """#1424: an experiment that waits for approval, or ended with a verdict and no decision. Nothing while `mifal-1384-lab`
    is off."""
    from . import lab, lab_budget, lab_trial

    if not lab.enabled(ctx.project.home):
        return []
    rows = lab.owner_rows(ctx.engine, ctx.id)
    if not rows:
        return []
    spent = lab_budget.spent_by(ctx.engine, [r.id or 0 for r in rows])
    out = []
    for row in rows:
        v = lab.view(row)
        waiting = row.state == "waiting"
        number = row.id or 0
        if waiting:
            budget = f", up to ${row.budget_usd:.2f}" if row.budget_usd is not None else ""
            summary = f"Experiment {number} waits for your approval{budget}. Nothing is spent until you sign."
        else:
            summary = f"Experiment {number} has a verdict and waits for your decision."
        out.append(AttentionItem(
            id=_id("lab", ctx.id, number, row.state), kind="lab", repo=ctx.id, repo_name=name, title=row.question or "",
            since=row.updated or None, summary=summary, action="review_experiment" if waiting else "read_verdict",
            link=repo_link(ctx.id, f"/lab/{number}"),
            lab=AttentionLab(
                experiment_id=number, question=row.question or "", budget_usd=row.budget_usd, spent_usd=spent.get(number, 0.0),
                verdict=row.verdict, result=v["result"], change=v["change"], min_difference=v.get("min_difference"),
                measure=lab_trial.measure_ref(row),
            ),
        ))
    return out


def _net_items(ctx: RepoContext, name: str) -> list[AttentionItem]:
    """#1480: an approved safety net that stopped, or cannot be measured, is one item that opens its gauges page. It is gone
    once the net is closed (a close sends the comment only)."""
    from .net_driver import result_text
    from .net_loop import HELD, NetLoop
    from .net_service import NetService

    out: list[AttentionItem] = []
    for view in NetService(ctx.project, None).list():
        if view.state != "approved":
            continue
        state = NetLoop(ctx.project, None, None).get(view.issue)  # type: ignore[arg-type]
        if state.stop.state not in HELD:
            continue
        stuck = state.stop.state == "cannot_measure"
        out.append(AttentionItem(
            id=_id("net_result", ctx.id, view.issue, state.stop.state), kind="net_result", repo=ctx.id, repo_name=name,
            title="The safety net cannot be measured" if stuck else "The safety net has a result",
            since=state.rounds[-1].at if state.rounds else None,
            summary=(state.stop.reason or state.next_step) if stuck else result_text(view, state, False),
            action="open_board", link=repo_link(ctx.id, "/net/gauges"),
        ))
    return out


def _manager_kind(row: Any) -> str:
    """`brain_recurring` for the "fix the source" offer (a fact the brain keeps re-learning), else `manager`."""
    if row.kind == "track_record" and store_detail(row).get("track_record") == "brain_recurring":
        return "brain_recurring"
    return "manager"


def store_detail(row: Any) -> dict[str, Any]:
    try:
        d = json.loads(row.detail_json or "{}")
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


REVIEW_KINDS = ("question", "needs_review")


def _stronger_coder_model(ctx: RepoContext, number: int | None) -> ModelEffort | None:
    """The preset of a send-back to the Coder when it is a stronger model than the ticket runs now (#1066)."""
    if number is None or ctx.runtime is None:
        return None
    from .runtime import coder_preset

    try:
        found = coder_preset.for_issue(ctx, number)
    except Exception:  # noqa: BLE001 - the item is shown without the extra button
        log.exception("attention: could not read the Coder model preset of #%s", number)
        return None
    return found[0] if found is not None and coder_preset.stronger(found[0], found[2]) else None


def _manager_items(ctx: RepoContext, name: str) -> tuple[list[AttentionItem], set[str]]:
    """The board manager's suggestions (#411, docs/manager.md): one item per problem that waits for the owner's choice,
    and the cause keys of those problems (their plain items are not listed next to them)."""
    from .runtime.manager import ledger, store
    from .settings import manager_enabled

    from .settings import load_settings

    manager_on = manager_enabled(ctx.project)
    if not manager_on and not load_settings(ctx.project).umbrellas:
        return [], set()  # nothing to list: no query
    rows = store.list_problems(ctx.engine, "waiting_owner")
    if not manager_on:  # the umbrella inspector's suggestions need no board manager (the umbrellas toggle gates them)
        rows = [r for r in rows if r.kind == "inspector"]
    if not rows:
        return [], set()
    with Session(ctx.engine) as s:
        issues = {i.number: i for i in s.exec(select(IssueRow)).all()}
    out: list[AttentionItem] = []
    keys: set[str] = set()
    for row in rows:
        event = store.get_event(ctx.engine, row.last_decision_id)
        data = store.data_of(event) if event is not None else {}
        if row.kind in REVIEW_KINDS and row.ticket is not None and ctx.runtime is not None:  # #1473: no recommendation before the owner's pick
            data = blind_pick.manager_data(data, row.summary, ctx.runtime.index.latest_for_issue(row.ticket))
        options = data.get("options")
        if row.kind in store.TEXT_KINDS:  # the daily digest, a finished watch: only text, the owner dismisses it
            keys.add(row.key)
            out.append(AttentionItem(
                id=_id("manager", row.key, row.last_decision_id), kind="manager", repo=ctx.id, repo_name=name,
                title="Manager digest" if row.kind == store.DIGEST_KIND else "Cause watch", since=row.first_seen, summary=row.summary, action="manager_apply",
                link=repo_link(ctx.id, "/manager"), problem_key=row.key,
            ))
            continue
        if not isinstance(options, list) or (not options and not data.get("dropped_for_state")):
            continue  # (no options left because the run's state refuses them all: the analysis is shown, Discuss only)
        issue = issues.get(row.ticket) if row.ticket is not None else None
        recommended = data.get("recommended")
        keys.add(row.key)
        offer = _promotion(ctx, row, options)
        out.append(AttentionItem(
            id=_id("manager", row.key, row.last_decision_id), kind=_manager_kind(row), repo=ctx.id, repo_name=name,
            workflow=issue.workflow_id if issue is not None else None, issue_number=row.ticket,
            title=issue.title if issue is not None else "", since=row.first_seen if event is None or row.kind in store.HOLD_KINDS else event.at,  # a held PR: since the hold, not the decision
            summary=str(data.get("analysis") or row.summary), action="manager_apply",
            link=row.link or repo_link(ctx.id), problem_key=row.key, promotion=offer,
            forecast=_forecast_of(options, recommended),
            cause=str(data["cause"]) if data.get("cause") else None,
            usual_choice=ledger.usual_choice(ctx.engine, row.kind, row.key) if row.kind in REVIEW_KINDS else None,
            coder_model=_stronger_coder_model(ctx, row.ticket),
            options=[
                AttentionOption(
                    index=i, label=str(o.get("label") or o.get("action")), why=str(o.get("why") or ""),
                    action=str(o.get("action")), recommended=i == recommended, draft=_draft_of(o), note=_note_of(o),
                    good=_lines_of(o, "good"), bad=_lines_of(o, "bad"), ugly=_lines_of(o, "ugly"),
                    unable=str(o["unable"]) if o.get("unable") else None,
                )
                for i, o in enumerate(options) if isinstance(o, dict)
            ],
        ))
    return out, keys


def build_repo(
    hub: Hub, ctx: RepoContext, name: str, github: str | None, raw: bool = False,
    grouped: set[tuple[str, str, int]] | None = None,
) -> list[AttentionItem]:
    """One open repo's items. A broken source is logged and skipped: it must not hide the others.

    `raw` is the plain list the board manager's detectors read: no `manager` items, and no plain item hidden. The
    displayed list shows a manager item instead of the plain item of the same cause."""
    out: list[AttentionItem] = []
    for label, fn in (("tickets", lambda: _ticket_items(ctx, name, set() if raw else grouped)), ("umbrellas", lambda: _umbrella_items(ctx, name)), ("design checks", lambda: _design_check_items(ctx, name)), ("author ok", lambda: _author_ok_items(ctx, name)),
                      ("tip compare", lambda: _tip_compare_items(ctx, name)), ("prod", lambda: _prod_items(ctx, name)),
                      ("setup", lambda: _setup_items(ctx, name)),
                      ("base", lambda: _base_items(ctx, name)),
                      ("base_red", lambda: _base_red_items(ctx, name)),
                      ("stubs", lambda: _stub_items(ctx, name)),
                      ("flaky_env", lambda: _flaky_env_items(ctx, name)),
                      ("challenges", lambda: _challenge_items(ctx, name)),
                      ("challenger actions", lambda: _challenger_action_items(ctx, name)),
                      ("lab", lambda: _lab_items(ctx, name)), ("safety net", lambda: _net_items(ctx, name))):
        try:
            out.extend(fn())
        except Exception:
            log.exception("attention: could not read %s of repo %s", label, ctx.id, extra={"repo": ctx.id})
    try:
        pending = hub._brain_pending(ctx, github)  # noqa: SLF001
    except Exception:
        log.exception("attention: could not read the brain of repo %s", ctx.id, extra={"repo": ctx.id})
        pending = 0
    if pending > 0:
        out.append(AttentionItem(
            id=_id("brain", ctx.id), kind="brain", repo=ctx.id, repo_name=name, action="approve_brain",
            summary=f"{pending} brain change{'s' if pending != 1 else ''} waiting for approval",
            link=repo_link(ctx.id, "/knowledge"),
        ))
    updated = getattr(hub, "agents_updated", {}).get(ctx.id)
    if updated:
        n = len(updated)
        out.append(AttentionItem(
            id=_id("agents_updated", ctx.id, *updated), kind="setup", repo=ctx.id, repo_name=name, action="fix_setup",
            summary=f"Updated {n} built-in agent{'s' if n != 1 else ''}: {', '.join(updated)}", link=repo_link(ctx.id, "/settings"),
        ))
    if raw:
        return out
    try:
        from .runtime.manager.detect import attention_cause_key

        suggestions, waiting = _manager_items(ctx, name)
        if waiting:
            asked = {attention_cause_key(i): i.questions for i in out if i.questions and attention_cause_key(i) in waiting}
            out = [i for i in out if attention_cause_key(i) not in waiting]
            suggestions = [  # #1474: the manager item that replaces a question shows that question
                i.model_copy(update={"questions": asked[i.problem_key]}) if i.problem_key in asked else i for i in suggestions
            ]
        out.extend(suggestions)
    except Exception:
        log.exception("attention: could not read the manager's suggestions of repo %s", ctx.id, extra={"repo": ctx.id})
    return out


def build(hub: Hub, repo: str | None = None) -> AttentionList:
    """The list for all repos (or one), oldest first."""
    from .settings import load_repo_settings

    items: list[AttentionItem] = []
    deaths = _all_deaths(hub)
    grouped = killed_outside.grouped_runs(deaths)
    for row in hub._rows():  # noqa: SLF001
        if repo is not None and row.id != repo:
            continue
        state, detail = hub._state_of(row)  # noqa: SLF001
        ctx = hub._contexts.get(row.id)  # noqa: SLF001
        if state != "ok" or ctx is None:
            if state != "ok":
                items.append(AttentionItem(
                    id=_id("setup", row.id, "folder"), kind="setup", repo=row.id, repo_name=row.name,
                    summary=detail or "The repo is not available", action="fix_setup", link=repo_link(row.id, "/settings"),
                ))
            continue
        try:
            github = load_repo_settings(ctx.project).repo or row.github
        except Exception:
            github = row.github
        items.extend(build_repo(hub, ctx, row.name, github, grouped=grouped))
    limit = _usage_limit_item(hub, items, repo)
    if limit is not None:
        items.append(limit)
    items.extend(_killed_items(hub, deaths, repo))
    items.sort(key=_sort_key)
    return AttentionList(items=items, counts=count(items))


def _all_deaths(hub: Hub) -> list[Any]:
    """The agents stopped from outside, of every open repo."""
    out: list[Any] = []
    for row in hub._rows():  # noqa: SLF001
        ctx = hub._contexts.get(row.id)  # noqa: SLF001
        if ctx is None or hub._state_of(row)[0] != "ok":  # noqa: SLF001
            continue
        try:
            out.extend(_deaths(ctx))
        except Exception:
            log.exception("attention: could not read the stopped agents of repo %s", row.id, extra={"repo": row.id})
    return out


def _killed_items(hub: Hub, deaths: list[Any], repo: str | None) -> list[AttentionItem]:
    """#1490: the agents of several steps stopped from outside within 10 seconds are one card, on the repo of the first one."""
    names = {r.id: r.name for r in hub._rows()}  # noqa: SLF001
    out: list[AttentionItem] = []
    for inc in killed_outside.incidents(deaths):
        home = inc.deaths[0].repo
        if repo is not None and repo not in {d.repo for d in inc.deaths}:
            continue
        home = repo or home
        out.append(AttentionItem(
            id=_id("agents_killed", inc.id()), kind="agents_killed", repo=home, repo_name=names.get(home, home),
            title=killed_outside.title(inc), since=inc.since(), summary=killed_outside.summary(inc), action="open_board",
            link=repo_link(home, ""),
        ))
    return out


def _usage_limit_item(hub: Hub, items: list[AttentionItem], repo: str | None) -> AttentionItem | None:
    """The Claude usage limit (#398) is one item for the account, on the first open repo (the list is per repo)."""
    from .runtime.usage_limit import clock_text

    limit = getattr(hub, "usage_limit", None)
    if limit is None or not limit.active() or limit.until is None or limit.since is None:
        return None
    rows = [r for r in hub._rows() if (repo is None or r.id == repo) and hub._state_of(r)[0] == "ok"]  # noqa: SLF001
    if not rows:
        return None
    return AttentionItem(
        id=_id("usage_limit", limit.since.isoformat()), kind="usage_limit", repo=rows[0].id, repo_name=rows[0].name,
        since=limit.since.isoformat(), summary=f"mifal paused until {clock_text(limit.until)}: Claude usage limit",
        action="wait", link="/",
    )


def count(items: list[AttentionItem]) -> AttentionCounts:
    by_kind: dict[str, int] = {}
    by_repo: dict[str, int] = {}
    for i in items:
        by_kind[i.kind] = by_kind.get(i.kind, 0) + 1
        by_repo[i.repo] = by_repo.get(i.repo, 0) + 1
    return AttentionCounts(total=len(items), by_kind=by_kind, by_repo=by_repo)


def signature(lst: AttentionList) -> str:
    """Changes when an item appears, goes away or is reworded; not on a pass that changed nothing."""
    data = json.dumps(sorted((i.id, i.summary) for i in lst.items))
    return hashlib.sha256(data.encode()).hexdigest()
