"""The board manager's eval set (#473): the four cases of 7 Dec as fixtures (`tests/manager_evals/*.json`).

In CI a fake agent reads the brief and decides from the facts in it: the test proves the deciding facts are in the brief
and that a decision made from them is the expected one. `MIFAL_EVAL_REAL=1` (use `scripts/manager_evals.py`) sends the
same briefs to the real models and prints what they decide; that costs money and is never run in CI."""

from __future__ import annotations

import os
import re

import pytest
from manager_evals import Built, build, cases, snapshot_files, snapshot_problems
from manager_helpers import Spy, decision, stub_ports
from test_manager_agent import go, switch_on
from test_manager_detect import ctx, rt  # noqa: F401  (fixtures)

from mifal.runtime.manager import agent, detect, facts, store
from mifal.runtime.ports import Ports
from mifal.schemas import ManagerDecision

CASES = cases()
BY_NAME = {c["ticket"]: c for c in CASES}


def option(action: str, label: str, extra: dict | None = None, **params):
    return {"action": action, "params": params, "label": label, "why": "from the facts in the brief", **(extra or {})}


def fake_decide(prompt: str) -> dict:
    """What a careful manager concludes from the brief: the rules of the prompt, applied to the facts."""
    if "NAMED FOR #" in prompt and "mergeStateStatus dirty" in prompt and "(none started)" in prompt:
        return decision(analysis="The PR conflicts with main, so no CI started; the branch carries another ticket's commits.",
                        options=[option("rebase_onto_base", "Rebase onto main", {
                            "good": ["drops the other ticket's commits, so the conflict goes"], "bad": ["one CI run on the new head"],
                            "ugly": ["a carried commit after the first own one would be dropped"],
                            "expect": {"within_min": 20, "sign": "the PR's checks start"}}),
                                 option("send_back", "Send back", note="x")],
                        recommended=0)
    waiting = "the wait is progressing" in prompt
    load = re.search(r"load average ([\d.]+) on (\d+) CPUs", prompt)
    loaded = bool(load) and float(load.group(1)) > int(load.group(2)) and "No result.json yet" in prompt
    others = len(re.findall(r"^- #\d+ run \d+ running", prompt, re.M)) > 1
    if waiting or (loaded and others):
        return decision(analysis="Nothing is stuck: the step waits for something that is progressing, or the machine is busy.",
                        options=[option("wait", "Wait and look again", {
                            "good": ["keeps the work that is progressing"], "bad": ["the owner looks again in 20 minutes"],
                            "expect": {"within_min": 20, "sign": "the step's test count moves"}}, minutes=20),
                                 option("cancel_run", "Cancel the run")],
                        recommended=0)
    return decision(analysis="Unclear.", options=[option("resume", "Resume"), option("cancel_run", "Cancel")], recommended=0)


def recommended(engine, key: str) -> str:
    row = store.get_problem(engine, key)
    data = store.data_of(store.get_event(engine, row.last_decision_id))
    return data["options"][data["recommended"]]["action"]


@pytest.mark.parametrize("case", CASES, ids=[str(c["ticket"]) for c in CASES])
def test_the_brief_holds_the_deciding_facts_and_a_decision_from_them_is_the_expected_one(ctx, rt, monkeypatch, case):  # noqa: F811
    switch_on(ctx.project)
    built: Built = build(case, ctx, rt, facts, monkeypatch)
    try:
        spy = Spy(lambda req: fake_decide(req.prompt))
        rt.ports = Ports(github=built.github, git=built.git, agents=spy, checks=None, fake=True)  # type: ignore[arg-type]
        row = built.row
        store.upsert_problem(ctx.engine, detect.Problem(key=row.key, kind=row.kind, ticket=row.ticket, summary=row.summary),
                             rt.manager_clock())
        brief = agent.build_brief(rt, row)
        for needle in case["expected"]["brief_contains"]:
            assert needle in brief, f"{case['name']}: the brief lacks {needle!r}"
        assert go(agent.decide(rt, row.key)) == "decided"
        assert recommended(ctx.engine, row.key) == case["expected"]["recommended_action"]
        options = {o["action"] for o in store.data_of(store.get_event(ctx.engine, store.get_problem(ctx.engine, row.key).last_decision_id))["options"]}
        assert case["expected"]["recommended_action"] in options
        assert recommended(ctx.engine, row.key) not in case["expected"]["must_not"]
        data = store.data_of(store.get_event(ctx.engine, store.get_problem(ctx.engine, row.key).last_decision_id))
        assert data["options"][data["recommended"]]["expect"] == case["expected"]["expect"]
    finally:
        built.close()


def test_the_fake_decisions_carry_good_bad_ugly_and_a_forecast_on_the_recommended_option():
    for prompt in ("NAMED FOR #1 mergeStateStatus dirty (none started)", "the wait is progressing"):
        d = ManagerDecision(**fake_decide(prompt))
        assert d.options[d.recommended].expect is not None and d.options[d.recommended].good


def test_every_fixture_names_its_cause_and_what_must_not_be_recommended():
    assert sorted(BY_NAME) == [455, 466, 467, 468]
    for case in CASES:
        expected = case["expected"]
        assert expected["cause"] and expected["recommended_action"] and expected["must_not"] and expected["brief_contains"]
        assert expected["recommended_action"] not in expected["must_not"]


@pytest.mark.skipif(os.environ.get("MIFAL_EVAL_REAL") != "1", reason="real models cost money: scripts/manager_evals.py")
@pytest.mark.parametrize("case", CASES, ids=[str(c["ticket"]) for c in CASES])
def test_real_models_decide(ctx, rt, monkeypatch, case):  # noqa: F811
    """Prints the decision of the real models; fails only when it recommends an action the fixture forbids."""
    from mifal.build import build_ports
    from mifal.settings import load_settings

    switch_on(ctx.project)
    built = build(case, ctx, rt, facts, monkeypatch)
    try:
        real = build_ports(ctx.project, load_settings(ctx.project))
        rt.ports = Ports(github=built.github, git=built.git, agents=real.agents, checks=None, fake=False)  # type: ignore[arg-type]
        store.upsert_problem(ctx.engine, detect.Problem(key=built.row.key, kind=built.row.kind, ticket=built.row.ticket,
                                                        summary=built.row.summary), rt.manager_clock())
        assert go(agent.decide(rt, built.row.key)) == "decided"
        got = recommended(ctx.engine, built.row.key)
        data = store.data_of(store.get_event(ctx.engine, store.get_problem(ctx.engine, built.row.key).last_decision_id))
        print(f"\n== {case['name']}\nexpected: {case['expected']['recommended_action']} ({case['expected']['cause']})\n"
              f"decided : {got} (confidence {data.get('confidence')}, model {data.get('model')})\n{data.get('analysis')}")
        for i, o in enumerate(data.get("options") or []):
            star = "*" if i == data.get("recommended") else " "
            print(f" {star} {o.get('action')}: {o.get('label')}")
            for key in ("good", "bad", "ugly"):
                for line in o.get(key) or []:
                    print(f"     {key}: {line}")
            if o.get("expect"):
                print(f"     expect: within {o['expect'].get('within_min')} min: {o['expect'].get('sign')}")
        assert got not in case["expected"]["must_not"]
    finally:
        built.close()


# ---- the snapshots: real cases the manager missed (#1033) ------------------------------------------------------------


def test_every_snapshot_parses_and_its_brief_is_redacted():
    """CI checks the files only; `scripts/manager_evals.py --snapshots` sends the briefs to the real models."""
    import json

    for path in snapshot_files():
        assert snapshot_problems(json.loads(path.read_text(encoding="utf-8"))) == [], path.name


def test_a_snapshot_with_a_secret_in_its_brief_is_refused(monkeypatch):
    from mifal.runtime import redact

    monkeypatch.setattr(redact, "default_redactor", lambda: redact.Redactor(env={}, extra_values=["s3cr3t-value-123456"]))
    case = {"kind": "run_failed", "brief": "token s3cr3t-value-123456", "expected": {"recommended_action": "resume", "must_not": []}}
    assert snapshot_problems(case) == ["the brief is not redacted"]


@pytest.mark.skipif(os.environ.get("MIFAL_EVAL_REAL") != "1", reason="real models cost money: scripts/manager_evals.py --snapshots")
@pytest.mark.parametrize("path", snapshot_files(), ids=lambda p: p.stem)
def test_real_snapshots_decide(ctx, rt, monkeypatch, path):  # noqa: F811
    """Sends the stored brief to the real models and prints how the case did; fails when the recommendation is in
    `must_not`, or is not `recommended_action` when the case names one."""
    import json

    from mifal.build import build_ports
    from mifal.settings import load_settings

    case = json.loads(path.read_text(encoding="utf-8"))
    switch_on(ctx.project)
    real = build_ports(ctx.project, load_settings(ctx.project))
    rt.ports = Ports(github=None, git=None, agents=real.agents, checks=None, fake=False)  # type: ignore[arg-type]
    monkeypatch.setattr(agent, "build_brief", lambda _rt, _row, redactor=None: case["brief"])
    key = f"snapshot:{path.stem}"
    store.upsert_problem(ctx.engine, detect.Problem(key=key, kind=case["kind"], ticket=None, summary=path.stem), rt.manager_clock())
    assert go(agent.decide(rt, key)) == "decided"
    got = recommended(ctx.engine, key)
    expected = case["expected"]
    print(f"\n== {path.stem} ({case['kind']})\nexpected: {expected['recommended_action']}  must not: {expected['must_not']}\ndecided : {got}")
    assert got not in expected["must_not"]
    if expected["recommended_action"]:
        assert got == expected["recommended_action"]
