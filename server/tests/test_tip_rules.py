"""Issue #1309: the rules the owner accepted: in the Planner's brief of that repo only, on each run, before and after."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from api_helpers import R, ctx_of
from engine_stubs import Harness
from test_prod_verify_agents import PLAIN
from tip_helpers import make_run

from mifal import dashboard_effort, tip_postmortem, tip_rules, tip_verdict
from mifal.runtime.paths import RuntimePaths
from mifal.schemas import TipRule

RULE = "Call it hard when the ticket touches 4 or more e2e specs"


class Spy:
    def __init__(self, inner) -> None:
        self.inner, self.prompts = inner, []

    async def run(self, req, on_trace):
        if req.role == "planner":
            self.prompts.append(req.prompt)
        return await self.inner.run(req, on_trace)


async def planner_run(h: Harness, title: str) -> tuple[list[str], list[str]]:
    spy = Spy(h.ports.agents)
    h.ports.agents = spy
    await h.rt.start()
    n = h.issue(title)
    await h.run_to_idle()
    ids = h.record(n).tip_rule_ids
    await h.rt.stop()
    return spy.prompts, ids


def test_an_accepted_rule_is_in_that_repos_planner_brief_and_the_run_records_it(tmp_path):
    async def main():
        a, b = Harness(tmp_path / "a", responses=[PLAIN]), Harness(tmp_path / "b", responses=[PLAIN])
        rule = tip_rules.add(a.engine, RULE, "tickets with many e2e specs were called easy", "pm1")
        prompts_a, ids_a = await planner_run(a, "Change the queue [fake:tip:sonnet:medium]")
        prompts_b, ids_b = await planner_run(b, "Change the queue [fake:tip:sonnet:medium]")
        assert prompts_a and all(RULE in p for p in prompts_a) and ids_a == [rule.id]
        assert prompts_b and all(RULE not in p for p in prompts_b) and ids_b == []

    asyncio.run(main())


def test_a_removed_rule_is_not_in_the_next_brief_and_not_recorded(tmp_path):
    async def main():
        h = Harness(tmp_path / "a", responses=[PLAIN])
        rule = tip_rules.add(h.engine, RULE)
        assert tip_rules.remove(h.engine, rule.id) and not tip_rules.remove(h.engine, rule.id)
        prompts, ids = await planner_run(h, "Change the queue")
        assert prompts and all(RULE not in p for p in prompts) and ids == []

    asyncio.run(main())


def test_at_most_ten_rules_per_repo(client):
    ctx = ctx_of(client)
    for i in range(10):
        tip_rules.add(ctx.engine, f"Rule {i}")
    with pytest.raises(tip_rules.RulesFull):
        tip_rules.add(ctx.engine, "One too many")
    r = client.delete(f"{R}/tip-rules/{tip_rules.load(ctx.engine)[0].id}")
    assert r.status_code == 204 and len(tip_rules.load(ctx.engine)) == 9
    assert client.delete(f"{R}/tip-rules/00000000").status_code == 404


def test_accepting_an_eleventh_rule_from_a_post_mortem_is_a_409(client):
    ctx = ctx_of(client)
    for i in range(10):
        tip_rules.add(ctx.engine, f"Rule {i}")
    tip_verdict._save(ctx.engine, tip_postmortem.KEY, [{  # noqa: SLF001
        "id": "abcdef0123", "from": "a", "to": "b", "created_at": "c", "answer_1": "x",
        "rules": [{"text": "An eleventh", "wrong_tickets": ["1/1"]}],
    }])
    r = client.post(f"{R}/tip-postmortems/abcdef0123/rules/0", json={"action": "accept"})
    assert r.status_code == 409 and r.json()["detail"].startswith("error:")
    assert len(tip_rules.load(ctx.engine)) == 10


# ---- the share of right tips before and after a rule

NOW = datetime(2026, 12, 20, tzinfo=timezone.utc)


def rows_for(client, spec: list[tuple[int, bool, bool]]) -> list:
    """`spec`: (days from the rule, has the rule, right). A right tip is easy with one round; a wrong one has 3 rounds."""
    ctx = ctx_of(client)
    dashboard_effort.clear_cache()
    items = []
    for i, (days, has, right) in enumerate(spec, start=1):
        make_run(ctx, i, tip=("sonnet", "medium"), group="easy", ran="medium", causes=() if right else ("check", "check"),
                 started=NOW + timedelta(days=days), rule_ids=["r1"] if has else [])
        items.append((RuntimePaths(ctx.project), str(i), 1))
    return tip_verdict.rows_for(items, {})


RULE_AT = TipRule(id="r1", text="x", accepted_at=NOW.isoformat())


def test_the_share_of_right_tips_before_and_after_comes_from_the_runs_records(client):
    # before: 2 right of 5 (40%); after, with the rule: 4 right of 5 (80%)
    spec = [(-3, False, i < 2) for i in range(5)] + [(2, True, i < 4) for i in range(5)]
    eff = tip_rules.effect(RULE_AT, rows_for(client, spec))
    assert (eff.before_runs, eff.after_runs, eff.before_share, eff.after_share) == (5, 5, 0.4, 0.8)
    assert eff.status == "helped"


def test_a_rule_that_did_not_help_is_said_so(client):
    spec = [(-3, False, i < 4) for i in range(5)] + [(2, True, i < 2) for i in range(5)]
    assert tip_rules.effect(RULE_AT, rows_for(client, spec)).status == "did_not_help"


def test_runs_after_the_rule_without_it_and_cant_tell_runs_are_not_counted(client):
    spec = [(-3, False, True)] * 5 + [(2, True, True)] * 4 + [(3, False, False)]  # the last: after, but its Planner lacked the rule
    eff = tip_rules.effect(RULE_AT, rows_for(client, spec))
    assert (eff.before_runs, eff.after_runs) == (5, 4) and eff.status == "not_enough"


def test_the_report_carries_each_rules_effect(client):
    ctx = ctx_of(client)
    rule = tip_rules.add(ctx.engine, RULE)
    make_run(ctx, 1, tip=("sonnet", "medium"), group="easy", ran="medium", rule_ids=[rule.id])
    rep = client.get(f"{R}/tip-report").json()
    assert rep["rules"][0]["id"] == rule.id
    assert rep["rule_effects"][0]["rule_id"] == rule.id and rep["rule_effects"][0]["after_runs"] == 1
    assert rep["rule_effects"][0]["status"] == "not_enough"
