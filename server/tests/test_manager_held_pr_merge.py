"""The merge manager itself holds a PR a send-back run replaced; the board manager follows that hold (#1186).

Unlike `test_manager_held_pr.py`, nothing here seeds the outcome: the real merge route evaluates a PR whose run
rebased it, and the manager's problem comes from what the merge manager stored. No agent is run."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from api_helpers import R, ctx_of, step
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import merge_on, outcome_of, seed, write_run_json  # noqa: F401  (fixtures and helpers)

from mifal import attention as attention_mod
from mifal import merge_manager as mm
from mifal.runtime.engine import Runtime
from mifal.runtime.manager import store
from mifal.runtime.manager.sweep import sweep_once
from mifal.schemas import RepoSettings, ReplacedPr
from mifal.schemas.settings import ManagerSettings
from mifal.settings import save_repo_settings

OLD, NEW = "a" * 40, "b" * 40


def test_a_replaced_pr_stays_one_open_problem_until_it_is_marked(live):  # noqa: F811
    ctx = ctx_of(live)
    save_repo_settings(ctx.project, RepoSettings(manager=ManagerSettings(enabled=True)))
    pr = seed(live, 80, "low")
    steps = [step(i, f"r{i}", f"Review {i}", "agent", role="reviewer", verdict="approve") for i in range(1, 8)]
    steps.append(step(8, "ci", "CI", "check", check_kind="ci", outcome="pass", ci_heads=[NEW]))
    write_run_json(live, 80, 1, replaced=ReplacedPr(pr=pr, old_head=OLD, new_head=NEW), steps=steps)

    out = outcome_of(live, 80)  # the real merge manager holds it
    assert out["outcome"] == "needs_review" and "replaced by run 1" in out["detail"]

    clock = {"now": datetime.now(timezone.utc)}
    rt = Runtime(ctx.project, ctx.engine, ctx.bus, loops=False)
    rt.manager_clock = lambda: clock["now"]
    rt.manager_attention = lambda: attention_mod._ticket_items(ctx, "test")  # noqa: SLF001

    for minutes in (0, 10, 40):  # a long hold: never "Cause gone"
        clock["now"] = datetime.now(timezone.utc) + timedelta(minutes=minutes)
        sweep_once(rt)
        [problem] = [p for p in store.list_problems(ctx.engine, None) if p.ticket == 80]
        assert (problem.kind, problem.state) == ("needs_review", "open")
    assert "Cause gone" not in [e.text for e in store.list_events(ctx.engine)]

    assert live.post(f"{R}/issues/80/reviewed", json={"reviewed": True}).status_code == 200
    sweep_once(rt)
    [problem] = [p for p in store.list_problems(ctx.engine, None) if p.ticket == 80]
    assert problem.state == "resolved"
    assert mm.review_marks(ctx.engine).get(80) is not None
