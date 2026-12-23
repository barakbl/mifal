"""Issue #1308: the effort comparison of the dashboard, counted from made-up runs."""

from __future__ import annotations

import json

from test_dashboard import two  # noqa: F401  (fixture)

from mifal import dashboard_effort as de
from mifal.runtime.paths import RuntimePaths


def run(tip_model="opus", tip_effort="high", *, group=None, ran=None, rounds=1, coder_cost=1.0, cost=3.0, ms=60_000,
        coder_ms=30_000, status="succeeded", changes=False) -> dict:
    steps = [
        {"role": "coder", "index": i + 1, "attempt": i + 1, "status": "succeeded", "effort": ran,
         "cost_usd": coder_cost / rounds, "duration_ms": coder_ms // rounds}
        for i in range(rounds)
    ]
    data: dict = {"status": status, "cost_usd": cost, "duration_ms": ms, "steps": steps,
                  "coder_tip": {"model": tip_model, "effort": tip_effort, "why": "x"}}
    if group:
        data["tip_effort"] = {"mode": "compare", "hard": group != "easy", "group": group, "from": "medium", "to": "high", "reason": "r"}
    if changes:
        data["model_changes"] = [{"at": "t", "by": "owner", "to": {"model": "opus", "effort": "max"}}]
    return data


def stored(group, *, own=None, reason="r", **kw) -> dict:
    data = run(group=group, **kw)
    data["tip_effort"]["reason"] = reason
    if own is not None:
        data["tip_effort"]["own_setting"] = own
    return data


def parsed(*runs: dict):
    return [de.parse_run(r) for r in runs]


def groups(cmp):
    return {g.key: g for g in cmp.groups}


def test_the_three_groups_and_their_numbers():
    runs = parsed(
        run(group="high", ran="high", rounds=1, coder_cost=1.0, cost=3.0, ms=100, coder_ms=40),
        run(group="high", ran="high", rounds=3, coder_cost=3.0, cost=5.0, ms=300, coder_ms=60, status="failed"),
        run(group="medium", ran="medium", rounds=2, coder_cost=2.0, cost=4.0),
        run("sonnet", "medium", group="easy", ran="medium"),
        run("sonnet", "low", group="easy", ran="medium", status="cancelled"),
    )
    g = groups(de.compare(runs))
    hi, med, easy = g["hard_high"], g["hard_medium"], g["easy"]
    assert (hi.runs, med.runs, easy.runs) == (2, 1, 2)
    assert hi.one_round_share == 0.5 and hi.avg_coder_rounds == 2.0 and hi.failed_share == 0.5
    assert hi.median_coder_cost_usd == 2.0 and hi.median_run_cost_usd == 4.0
    assert hi.median_coder_ms == 50 and hi.median_run_ms == 200
    assert med.one_round_share == 0.0 and med.avg_coder_rounds == 2.0
    assert easy.failed_share == 0.5 and not hi.enough


def test_an_old_run_without_an_effort_counts_as_medium_and_is_marked():
    cmp = de.compare(parsed(run(ran=None), run(ran="medium"), run(ran="high"), run("sonnet", "low", ran=None)))
    g = groups(cmp)
    assert g["hard_medium"].runs == 2 and g["hard_medium"].default_effort_runs == 1
    assert g["hard_high"].runs == 1 and g["easy"].runs == 1 and g["easy"].default_effort_runs == 0


def test_an_owner_change_is_left_out_and_counted():
    cmp = de.compare(parsed(run(group="high", changes=True), run(group="high"), run("sonnet", "low", group="easy", changes=True)))
    assert cmp.owner_excluded == 2 and groups(cmp)["hard_high"].runs == 1 and groups(cmp)["easy"].runs == 0


def test_both_cases_of_the_table_are_grouped_by_the_effort_that_ran():
    # compare, odd ticket, the Coder already at high: the record now says high
    assert parsed(stored("high", own=False, ran="high"))[0].group == "hard_high"
    # a retry of a hard ticket the owner set to low: left out
    assert parsed(stored("low", own=True, ran="low"))[0].group is None


def test_an_owners_model_on_a_retry_is_left_out_without_model_changes():
    assert parsed(stored("high", own=True))[0].group is None  # no model_changes in this run.json


def test_a_hard_run_at_low_effort_is_left_out_even_without_the_owner():
    assert parsed(stored("low", own=False, ran="low"))[0].group is None


def test_a_stored_run_without_the_new_field_reads_as_before():
    assert parsed(stored("high"))[0].group == "hard_high"
    assert parsed(stored("medium"))[0].group == "hard_medium"
    assert parsed(stored("easy"))[0].group == "easy"
    assert parsed(stored("high", changes=True))[0].group is None
    assert parsed(stored("high", reason="the ticket's own setting wins"))[0].group is None


def test_runs_without_a_tip_or_unfinished_do_not_count():
    no_tip = run()
    no_tip["coder_tip"] = None
    assert de.parse_run(no_tip) is None and de.parse_run(run(status="running")) is None
    assert de.compare([]).groups == []


def test_under_twenty_runs_is_not_enough():
    cmp = de.compare(parsed(*[run(group="high", ran="high") for _ in range(19)], *[run(group="medium", ran="medium") for _ in range(25)]))
    g = groups(cmp)
    assert not g["hard_high"].enough and g["hard_medium"].enough
    assert cmp.difference == "not_enough" and cmp.difference_points is None


def many(group, n_one, n_more, ran):
    return [run(group=group, ran=ran, rounds=1) for _ in range(n_one)] + [run(group=group, ran=ran, rounds=3) for _ in range(n_more)]


def test_a_difference_more_than_chance():
    cmp = de.compare(parsed(*many("high", 80, 20, "high"), *many("medium", 40, 60, "medium")))
    assert cmp.difference == "more_than_chance" and cmp.difference_points == 40.0


def test_a_difference_that_could_be_chance():
    cmp = de.compare(parsed(*many("high", 12, 8, "high"), *many("medium", 10, 10, "medium")))
    assert cmp.difference == "could_be_chance" and cmp.difference_points == 10.0


def test_the_rule_is_two_standard_errors():
    # p1 = .6, n1 = 100; p2 = .5, n2 = 100: limit = 2 * sqrt(.0024 + .0025) = .14 > .10
    assert not de.more_than_chance(0.6, 100, 0.5, 100)
    assert de.more_than_chance(0.7, 100, 0.5, 100)


def test_the_report_reads_run_jsons_and_ignores_unreadable_ones(project):
    paths = RuntimePaths(project)
    de.clear_cache()
    for i, data in enumerate([run(group="high", ran="high"), run("sonnet", "low", group="easy")], start=1):
        path = paths.run_json(str(i), 1)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
    bad = paths.run_json("3", 1)
    bad.parent.mkdir(parents=True, exist_ok=True)
    bad.write_text("{", encoding="utf-8")
    cmp = de.effort_comparison([(paths, "1", 1), (paths, "2", 1), (paths, "3", 1), (paths, "4", 1)])
    assert [g.runs for g in cmp.groups] == [1, 0, 1]
    de.clear_cache()


def test_the_dashboard_carries_the_comparison(client, two):
    from test_dashboard import dash

    assert dash(client)["breakdowns"]["effort_comparison"]["groups"] == []


def test_runs_on_different_models_are_compared_apart():
    """#1349: a 5.5 run and a 5.6 run are never in the same group; the numbers say which model they belong to."""
    def on(model: str, at: str, **kw) -> dict:
        data = run(group="high", ran="high", **kw)
        data["created_at"] = at
        data["steps"][0]["model"] = model
        return data

    runs = parsed(
        on("claude-sonnet-5-5", "2026-12-01", rounds=3),
        on("claude-sonnet-5-5", "2026-12-02", rounds=3),
        on("claude-sonnet-5-6", "2026-12-23", rounds=1),
    )
    cmp = de.compare(runs)
    assert cmp.model == "claude-sonnet-5-6"  # the latest run's model
    assert groups(cmp)["hard_high"].runs == 1 and groups(cmp)["hard_high"].avg_coder_rounds == 1.0
    [old] = cmp.other_models
    assert old.model == "claude-sonnet-5-5" and groups(old)["hard_high"].runs == 2 and groups(old)["hard_high"].avg_coder_rounds == 3.0
    assert de.compare(parsed(run(group="high", ran="high"))).other_models == []
