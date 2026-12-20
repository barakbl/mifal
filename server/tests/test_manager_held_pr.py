"""A PR the merge manager holds for the owner is one open manager problem (#1186): the real reason everywhere, the
stacked PRs, Mark reviewed as the owner's click, and no "Cause gone" while the PR still waits. Agents are never run."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from api_helpers import add_issue, ctx_of, save_workflow, step, write_run
from sqlmodel import Session

from mifal import attention as attention_mod
from mifal import merge_hold
from mifal import merge_manager as mm
from mifal import merge_store
from mifal.db import IssueRow
from mifal.runtime.engine import Runtime
from mifal.runtime.manager import actions, agent, levels, store
from mifal.runtime.manager.sweep import sweep_once
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.runindex import RunIndex, save_record
from mifal.schemas import MergeOutcome, PrRef, RepoSettings, ReplacedPr
from mifal.schemas.settings import ManagerSettings
from mifal.settings import save_repo_settings

NOW = datetime.now(timezone.utc)
OLD, NEW = "73df2ab" + "0" * 33, "498a8b0" + "0" * 33
REASON = "PR #42 was replaced by run 2: review before merging"


def ago(minutes: float) -> str:
    return (NOW - timedelta(minutes=minutes)).isoformat()


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def ctx(client):
    c = ctx_of(client)
    save_workflow(c.project, c.engine, "default", activate=True)
    save_repo_settings(c.project, RepoSettings(manager=ManagerSettings(enabled=True)))
    return c


@pytest.fixture
def rt(ctx, monkeypatch):
    monkeypatch.setattr(mm, "enabled", lambda project: True)
    r = Runtime(ctx.project, ctx.engine, ctx.bus, loops=False)
    r.manager_clock = Clock()
    r.manager_attention = lambda: attention_mod._ticket_items(ctx, "test")  # noqa: SLF001
    return r


def issue(ctx, number: int) -> None:
    add_issue(ctx.engine, number)
    with Session(ctx.engine) as s:
        row = s.get(IssueRow, number)
        row.author, row.workflow_id = "owner", "default"
        s.add(row)
        s.commit()


def run(ctx, number: int, seq: int, *, pr: int | None = None, replaced=None, steps=None, stack_on: int | None = None):
    rec = write_run(ctx.project, ctx.engine, str(number), seq, status="succeeded", workflow_id="default", workflow_version=1,
                    steps=steps, pr=PrRef(number=pr, url="u", state="open") if pr else None)
    rec.finished_at, rec.replaced, rec.stack_on = ago(30), replaced, stack_on
    save_record(RuntimePaths(ctx.project), rec)
    RunIndex(ctx.project, ctx.engine).upsert(rec)


def approved_steps(n: int = 7, ci: bool = True):
    out = [step(i, f"r{i}", f"Review {i}", "agent", role="reviewer", verdict="approve") for i in range(1, n + 1)]
    if ci:
        out.append(step(n + 1, "ci", "CI", "check", check_kind="ci", outcome="pass", ci_heads=[NEW]))
    return out


def failed_stage(ctx) -> None:
    mm.write_stage(ctx.engine, 3, {"status": "failed", "pr": 42, "head": NEW, "n": 1, "run_seq": 2, "category": "review",
                                   "summary": REASON, "detail": REASON, "finished_at": ago(10)})


def held(ctx, *, steps=None, stacked: bool = False) -> None:
    issue(ctx, 3)
    run(ctx, 3, 1, pr=42)
    run(ctx, 3, 2, pr=42, replaced=ReplacedPr(pr=42, old_head=OLD, new_head=NEW), steps=approved_steps() if steps is None else steps)
    if stacked:
        issue(ctx, 4)
        run(ctx, 4, 1, pr=43, stack_on=3)


def only_problem(ctx):
    [p] = [q for q in store.list_problems(ctx.engine, None) if q.ticket == 3]
    return p


def test_a_failed_then_needs_review_hold_is_one_open_problem(ctx, rt):
    held(ctx)
    mm.remember_outcomes(ctx.engine, [MergeOutcome(number=3, pr=42, outcome="merge_failed", detail=REASON)])
    failed_stage(ctx)
    sweep_once(rt)
    first = only_problem(ctx)
    assert (first.kind, first.state) == ("needs_review", "open")  # a failed stage that says "review" is a hold

    # the merge manager then stores needs_review: the same problem, never "Cause gone"
    mm.remember_outcomes(ctx.engine, [MergeOutcome(number=3, pr=42, outcome="needs_review", detail=REASON)])
    mm.write_stage(ctx.engine, 3, None)
    rt.manager_clock.now = NOW + timedelta(minutes=20)
    sweep_once(rt)
    again = only_problem(ctx)
    assert (again.key, again.state, again.first_seen) == (first.key, "open", first.first_seen)
    assert "Cause gone" not in [e.text for e in store.list_events(ctx.engine)]


def test_a_merge_failed_problem_moves_kind_without_closing(ctx, rt):
    held(ctx)
    mm.remember_outcomes(ctx.engine, [MergeOutcome(number=3, pr=42, outcome="merge_failed", detail="boom")])
    mm.write_stage(ctx.engine, 3, {"status": "failed", "pr": 42, "head": NEW, "n": 1, "run_seq": 2, "category": "ci",
                                   "summary": "Tests failed", "finished_at": ago(10)})
    sweep_once(rt)
    first = only_problem(ctx)
    assert first.kind == "merge_failed"
    failed_stage(ctx)
    sweep_once(rt)
    moved = only_problem(ctx)
    assert (moved.key, moved.kind, moved.state) == (first.key, "needs_review", "open")
    assert any("Moved from merge_failed to needs_review" in e.text for e in store.list_events(ctx.engine))


def test_a_hold_with_an_auto_risk_level_is_still_held_and_open_across_sweeps(ctx, rt):
    held(ctx)
    mm.remember_outcomes(ctx.engine, [MergeOutcome(number=3, pr=42, outcome="needs_review", detail=REASON)])
    for minutes in (0, 10, 20):
        rt.manager_clock.now = NOW + timedelta(minutes=minutes)
        sweep_once(rt)
        assert only_problem(ctx).state == "open"


def test_it_resolves_when_the_pr_is_marked(ctx, rt):
    held(ctx)
    mm.remember_outcomes(ctx.engine, [MergeOutcome(number=3, pr=42, outcome="needs_review", detail=REASON)])
    sweep_once(rt)
    assert only_problem(ctx).state == "open"
    merge_store.write_mark(ctx.engine, 3, 42, 2, NEW)
    sweep_once(rt)
    assert only_problem(ctx).state == "resolved"


def test_it_resolves_when_the_pr_merges(ctx, rt):
    held(ctx)
    mm.remember_outcomes(ctx.engine, [MergeOutcome(number=3, pr=42, outcome="needs_review", detail=REASON)])
    sweep_once(rt)
    mm.remember_outcomes(ctx.engine, [MergeOutcome(number=3, pr=42, outcome="merged", detail="")])
    with Session(ctx.engine) as s:  # the merge closes the issue
        row = s.get(IssueRow, 3)
        row.state = "closed"
        s.add(row)
        s.commit()
    sweep_once(rt)
    assert only_problem(ctx).state == "resolved"


def test_the_item_and_the_brief_carry_the_reason_the_run_and_its_reviews(ctx, rt):
    held(ctx, stacked=True)
    mm.remember_outcomes(ctx.engine, [MergeOutcome(number=3, pr=42, outcome="needs_review", detail=REASON)])
    failed_stage(ctx)
    [item] = [i for i in attention_mod._ticket_items(ctx, "test") if i.issue_number == 3]  # noqa: SLF001
    assert item.kind == "needs_review"
    for part in ("replaced by run 2", "73df2ab", "498a8b0", "7 reviews approved", "CI passed", "#4 waits behind it"):
        assert part in item.summary
    sweep_once(rt)
    brief = agent.build_brief(rt, only_problem(ctx))
    for part in ("Merge outcome: needs_review", "category review", "replaced by run 2", "7 of 7 reviews approved", "#4"):
        assert part in brief
    assert "mark_reviewed" not in brief.split("## Actions you may offer")[1]  # never offered to the agent


def test_the_generic_text_is_only_the_fallback(ctx, rt):
    issue(ctx, 3)
    run(ctx, 3, 1, pr=42)
    mm.remember_outcomes(ctx.engine, [MergeOutcome(number=3, pr=42, outcome="needs_review", detail="")])
    [item] = [i for i in attention_mod._ticket_items(ctx, "test") if i.issue_number == 3]  # noqa: SLF001
    assert item.summary == "PR #42 waits for you to mark it reviewed"


def test_a_replaced_pr_with_approved_reviews_and_ci_recommends_mark_reviewed(ctx, rt):
    held(ctx)
    mm.remember_outcomes(ctx.engine, [MergeOutcome(number=3, pr=42, outcome="needs_review", detail=REASON)])
    sweep_once(rt)
    row = only_problem(ctx)
    decision = agent.held_decision(row)
    assert decision is not None
    best = decision["options"][decision["recommended"]]
    assert best["action"] == "mark_reviewed" and "73df2ab" in best["why"] and "Run 2" in best["why"]
    assert "mark_reviewed" in actions.ACTIONS and "mark_reviewed" in actions.OWNER_CLICK


def test_no_recommendation_when_a_review_did_not_approve_or_ci_did_not_pass(ctx, rt):
    held(ctx, steps=approved_steps(ci=False))
    mm.remember_outcomes(ctx.engine, [MergeOutcome(number=3, pr=42, outcome="needs_review", detail=REASON)])
    sweep_once(rt)
    facts = merge_hold.facts_for(ctx.project, ctx.engine, 3, 2)
    assert facts.replaced_by_run == 2 and not facts.ci_passed and not facts.recommend_mark
    assert agent.held_decision(only_problem(ctx)) is None


def test_mark_reviewed_is_never_automatic(ctx):
    settings = ManagerSettings(levels={"mark_reviewed": "auto"})
    assert levels.level_of(settings, "mark_reviewed") == "suggest"
    assert "mark_reviewed" in levels.OWNER_ONLY
    assert levels.level_of(ManagerSettings(levels={"mark_reviewed": "off"}), "mark_reviewed") == "off"
