"""Issue #1382: the dashboard's Planner comparison: the stronger Planner against the one that stays, counted by code from
made-up records. No model runs."""

from __future__ import annotations

import json
from itertools import count

import pytest
from api_helpers import iso_ago, step, write_run
from test_api_integration import live  # noqa: F401  (fixture)
from api_helpers import ctx_of

from mifal import dashboard_planner as dp
from mifal.runtime.paths import RuntimePaths
from mifal.schemas import PlannerBoostRecord
from mifal.runtime.runindex import save_record

_ticket = count(100)


def patch(*files: str, renames: tuple[tuple[str, str], ...] = ()) -> str:
    out = []
    for f in files:
        out.append(f"diff --git a/{f} b/{f}\nindex 111..222 100644\n--- a/{f}\n+++ b/{f}\n@@ -1 +1 @@\n-a\n+b\n")
    for old, new in renames:
        out.append(f"diff --git a/{old} b/{new}\nsimilarity index 90%\nrename from {old}\nrename to {new}\n")
    return "".join(out)


def make(
    project, group="boosted", *, plan: list[str] | None = ("src/a.py",), diff: str | None = None, rounds=1, planner_cost=1.0,
    coder_cost=1.0, rework_cost=0.5, status="succeeded", ms=60_000, with_plan_file=True,
) -> dict:
    """The run.json of a finished run (as a dict) and the files its steps leave: planner.json and the first diff.patch."""
    paths, ticket = RuntimePaths(project), str(next(_ticket))
    steps: list[dict] = [
        {"id": "02-planner", "index": 2, "node_type": "agent", "role": "planner", "status": "succeeded", "cost_usd": planner_cost,
         "files": {"planner": "planner.json"}},
    ]
    for i in range(rounds):
        steps.append({
            "id": f"{4 + i * 2:02d}-coder", "index": 4 + i * 2, "attempt": i + 1, "node_type": "agent", "role": "coder",
            "status": "succeeded", "cost_usd": coder_cost if i == 0 else rework_cost, "files": {"diff": "diff.patch"},
        })
        if i + 1 < rounds:  # a check between the rounds: its cost is rework too
            steps.append({"id": f"{5 + i * 2:02d}-check", "index": 5 + i * 2, "node_type": "check", "role": None, "status": "failed", "cost_usd": 0.0})
    if with_plan_file:
        d = paths.step_dir(ticket, 1, "02-planner")
        d.mkdir(parents=True, exist_ok=True)
        (d / "planner.json").write_text(json.dumps({"files": plan} if plan is not None else {}), encoding="utf-8")
    if diff is not None:
        d = paths.step_dir(ticket, 1, "04-coder")
        d.mkdir(parents=True, exist_ok=True)
        (d / "diff.patch").write_text(diff, encoding="utf-8")
    return {
        "status": status, "cost_usd": planner_cost + coder_cost + (rounds - 1) * rework_cost, "duration_ms": ms, "steps": steps,
        "planner_boost": {"mode": "compare", "group": group, "from": {}, "to": {}, "reason": "r"},
        "_ticket": ticket,
    }


def parse(project, data: dict) -> dp._Run | None:
    return dp.parse_run(data, RuntimePaths(project), data["_ticket"], 1)


def parsed(project, *datas: dict) -> list[dp._Run]:
    return [r for d in datas if (r := parse(project, d)) is not None]


# ---- one run -----------------------------------------------------------------------------------------------------


def test_drift_is_the_share_of_code_files_outside_the_plan(project):
    run = parse(project, make(project, plan=["src/a.py"], diff=patch("src/a.py", "src/b.py", "src/c.py", "src/d.py")))
    assert run is not None and run.drift == 0.75 and run.code_files == 4
    full = parse(project, make(project, plan=["src/"], diff=patch("src/a.py", "src/b.py")))
    assert full is not None and full.drift == 0.0


def test_tests_docs_lock_files_and_generated_files_do_not_count(project):
    diff = patch(
        "src/a.py", "tests/test_a.py", "web/src/a.test.ts", "docs/guide.md", "README.md", "uv.lock", "web/package-lock.json",
        "web/dist/app.js", "src/api.min.js", "src/x_pb2.py",
    )
    run = parse(project, make(project, plan=["src/a.py"], diff=diff))
    assert run is not None and run.code_files == 1 and run.drift == 0.0


def test_a_renamed_file_is_planned_by_its_old_or_its_new_name(project):
    by_old = parse(project, make(project, plan=["src/old.py"], diff=patch(renames=(("src/old.py", "src/new.py"),))))
    by_new = parse(project, make(project, plan=["src/new.py"], diff=patch(renames=(("src/old.py", "src/new.py"),))))
    neither = parse(project, make(project, plan=["src/other.py"], diff=patch(renames=(("src/old.py", "src/new.py"),))))
    assert by_old is not None and by_old.drift == 0.0 and by_new is not None and by_new.drift == 0.0
    assert neither is not None and neither.drift == 1.0 and neither.code_files == 1


def test_a_run_without_a_diff_has_no_drift_and_no_size_but_counts_elsewhere(project):
    run = parse(project, make(project, diff=None, rounds=2))
    assert run is not None and run.drift is None and run.code_files is None and run.coder_rounds == 2
    g = dp.compare([run]).groups[0]
    assert g.runs == 1 and g.drift_runs == 0 and g.median_drift is None and g.drift_over_share is None and g.avg_coder_rounds == 2.0
    assert dp.compare([run]).sizes == []


def test_a_plan_without_files_has_no_drift(project):
    for plan in (None, []):
        run = parse(project, make(project, plan=plan, diff=patch("src/a.py")))
        assert run is not None and run.drift is None and run.code_files == 1
    missing = parse(project, make(project, diff=patch("src/a.py"), with_plan_file=False))
    assert missing is not None and missing.drift is None


def test_a_diff_with_only_tests_and_docs_has_no_code_files(project):
    run = parse(project, make(project, diff=patch("tests/test_a.py", "docs/a.md")))
    assert run is not None and run.drift is None and run.code_files == 0
    assert dp.compare([run]).sizes == []  # in no size group


def test_only_the_first_coder_round_counts_for_drift(project):
    data = make(project, plan=["src/a.py"], diff=patch("src/a.py"), rounds=3)
    paths = RuntimePaths(project)
    later = paths.step_dir(data["_ticket"], 1, "06-coder")
    later.mkdir(parents=True, exist_ok=True)
    (later / "diff.patch").write_text(patch("src/a.py", "src/fix1.py", "src/fix2.py"), encoding="utf-8")
    run = parse(project, data)
    assert run is not None and run.drift == 0.0 and run.code_files == 1


def test_an_interrupted_coder_step_is_not_a_round(project):
    data = make(project, plan=["src/a.py"], diff=patch("src/a.py", "src/b.py"))
    data["steps"].insert(1, {
        "id": "03-coder", "index": 3, "attempt": 1, "node_type": "agent", "role": "coder", "status": "interrupted",
        "cost_usd": 0.3, "files": {"diff": "diff.patch"},
    })
    run = parse(project, data)
    # the re-run is the first round: no rework, and the drift comes from its diff (the interrupted step left none)
    assert run is not None and run.coder_rounds == 1 and run.rework_cost == 0.0
    assert run.drift == 0.5 and run.code_files == 2


def test_costs_and_rounds(project):
    run = parse(project, make(project, rounds=3, planner_cost=1.5, coder_cost=2.0, rework_cost=0.5, diff=patch("src/a.py")))
    assert run is not None
    assert run.coder_rounds == 3 and run.planner_cost == 1.5
    # everything from the 2nd Coder step on: two Coder steps and the check between them
    assert run.rework_cost == 1.0 and run.run_cost == 4.5
    one = parse(project, make(project, rounds=1))
    assert one is not None and one.rework_cost == 0.0 and one.coder_rounds == 1


def test_runs_without_a_record_or_not_finished_are_not_counted(project):
    assert parse(project, {**make(project), "planner_boost": None}) is None
    assert parse(project, make(project, status="running")) is None
    assert parse(project, {**make(project), "planner_boost": {"mode": "off", "group": "easy"}}) is None


def test_a_failed_run_counts_as_failed(project):
    run = parse(project, make(project, status="failed"))
    assert run is not None and run.failed


# ---- the comparison ----------------------------------------------------------------------------------------------


def test_the_two_groups_side_by_side(project):
    runs = parsed(
        project,
        make(project, "boosted", rounds=1, planner_cost=1.4, rework_cost=0.0, diff=patch("src/a.py"), plan=["src/a.py"], ms=100),
        make(project, "boosted", rounds=3, planner_cost=1.6, coder_cost=1.0, rework_cost=1.0, diff=patch("src/a.py", "src/b.py"), ms=300, status="failed"),
        make(project, "stays", rounds=2, planner_cost=0.7, coder_cost=1.0, rework_cost=2.0, diff=patch("src/a.py"), plan=["src/z.py"], ms=200),
        make(project, "own_setting"),
    )
    cmp = dp.compare(runs)
    boosted, stays = cmp.groups
    assert (boosted.key, boosted.label, stays.key, stays.label) == ("boosted", "Stronger Planner", "stays", "Stays")
    assert (boosted.runs, stays.runs, cmp.own_excluded) == (2, 1, 1)
    assert boosted.one_round_share == 0.5 and boosted.avg_coder_rounds == 2.0 and boosted.failed_share == 0.5
    assert boosted.avg_planner_cost_usd == 1.5 and boosted.median_planner_cost_usd == 1.5
    assert boosted.avg_rework_cost_usd == 1.0 and boosted.median_rework_cost_usd == 1.0  # (0 + 2) / 2
    assert boosted.median_run_ms == 200
    assert (boosted.drift_runs, boosted.median_drift, boosted.drift_over_share) == (2, 0.25, 0.5)  # 0 and 0.5
    assert (stays.drift_runs, stays.median_drift, stays.drift_over_share) == (1, 1.0, 1.0)
    assert stays.avg_rework_cost_usd == 2.0 and stays.one_round_share == 0.0
    assert not boosted.enough and not stays.enough
    assert cmp.difference == "not_enough" and cmp.extra_plan_cost_usd is None and cmp.rework_saved_usd is None


def test_the_size_groups_split_by_code_files_of_the_first_diff(project):
    files = lambda n: patch(*[f"src/f{i}.py" for i in range(n)])  # noqa: E731
    runs = parsed(
        project,
        *[make(project, "boosted", diff=files(n), plan=["src/"]) for n in (1, 3, 4, 8, 9, 20)],
        make(project, "stays", diff=files(2), plan=["src/"]), make(project, "stays", diff=files(10), plan=["src/"]),
    )
    sizes = {s.key: {g.key: g.runs for g in s.groups} for s in dp.compare(runs).sizes}
    assert sizes == {"1-3": {"boosted": 2, "stays": 1}, "4-8": {"boosted": 2, "stays": 0}, "9+": {"boosted": 2, "stays": 1}}
    assert [s.key for s in dp.compare(runs).sizes] == ["1-3", "4-8", "9+"]


def test_too_few_runs_in_a_group_say_not_enough(project):
    runs = parsed(project, *[make(project, "boosted") for _ in range(19)], *[make(project, "stays") for _ in range(25)])
    cmp = dp.compare(runs)
    assert [g.enough for g in cmp.groups] == [False, True] and cmp.difference == "not_enough"
    assert cmp.difference_points is None and cmp.extra_plan_cost_usd is None and cmp.rework_saved_usd is None


def test_twenty_runs_each_give_the_cost_lines_and_whether_it_is_more_than_chance(project):
    cheap = [make(project, "boosted", planner_cost=1.5, rework_cost=0.2, rounds=1) for _ in range(20)]
    dear = [make(project, "stays", planner_cost=0.5, rework_cost=1.0, rounds=3) for _ in range(20)]
    cmp = dp.compare(parsed(project, *cheap, *dear))
    assert [g.enough for g in cmp.groups] == [True, True]
    assert cmp.difference == "more_than_chance" and cmp.difference_points == 100.0
    # rework of three rounds: the 2nd and 3rd Coder steps and the check between them, 1.0 + 1.0 + 0.0, against 0 for one round
    assert cmp.extra_plan_cost_usd == 1.0 and cmp.rework_saved_usd == pytest.approx(2.0 - 0.0)
    mixed = [make(project, "boosted", rounds=1 if i % 2 else 2) for i in range(20)] + [make(project, "stays", rounds=1 if i % 2 else 2) for i in range(20)]
    same = dp.compare(parsed(project, *mixed))
    assert same.difference == "could_be_chance" and same.difference_points == 0.0


def test_a_negative_saving_and_a_cheaper_plan_keep_their_sign(project):
    boosted = [make(project, "boosted", planner_cost=0.2, rework_cost=2.0, rounds=2) for _ in range(20)]
    stays = [make(project, "stays", planner_cost=0.6, rework_cost=0.5, rounds=2) for _ in range(20)]
    cmp = dp.compare(parsed(project, *boosted, *stays))
    assert cmp.extra_plan_cost_usd == pytest.approx(-0.4) and cmp.rework_saved_usd == pytest.approx(-1.5)


def test_no_runs_at_all_and_only_own_setting_runs(project):
    assert dp.compare([]).groups == [] and dp.compare([]).difference == "not_enough"
    only_own = dp.compare(parsed(project, make(project, "own_setting"), make(project, "own_setting")))
    assert only_own.groups == [] and only_own.own_excluded == 2


# ---- the endpoint ------------------------------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _fresh_cache():
    dp.clear_cache()
    yield
    dp.clear_cache()


def test_the_dashboard_endpoint_carries_the_comparison(live):
    body = live.get("/api/dashboard").json()
    cmp = body["breakdowns"]["planner_comparison"]
    assert cmp["groups"] == [] and cmp["sizes"] == [] and cmp["own_excluded"] == 0 and cmp["difference"] == "not_enough"
    ctx = ctx_of(live)
    paths = RuntimePaths(ctx.project)
    for ticket, group in ((501, "boosted"), (502, "stays"), (503, "own_setting")):
        rec = write_run(
            ctx.project, ctx.engine, str(ticket), 1, status="succeeded", workflow_id="default", workflow_version=1,
            started_at=iso_ago(3600), duration_ms=60_000, cost_usd=3.0,
            steps=[step(2, "p", "Planner", role="planner", cost_usd=1.0), step(4, "c", "Coder", role="coder", cost_usd=2.0)],
        )
        rec.planner_boost = PlannerBoostRecord(mode="compare", group=group, reason="r")  # type: ignore[arg-type]
        rec.finished_at = iso_ago(3000)
        save_record(paths, rec)
        ctx.runtime.index.upsert(rec)
    got = live.get("/api/dashboard").json()["breakdowns"]["planner_comparison"]
    assert [(g["key"], g["runs"]) for g in got["groups"]] == [("boosted", 1), ("stays", 1)] and got["own_excluded"] == 1
    assert got["groups"][0]["avg_planner_cost_usd"] == 1.0 and got["groups"][0]["one_round_share"] == 1.0
