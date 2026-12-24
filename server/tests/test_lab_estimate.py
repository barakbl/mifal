"""The estimate of a Planner Trial before approval (#1388): past Planner steps of the repo, else the price ratio, and which one."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from lab_helpers import REPO, body, project

from mifal import lab, lab_estimate
from mifal.db import create_tables, make_engine
from mifal.models import OPUS, SONNET
from mifal.runtime.paths import RuntimePaths


def write(root: Path, steps: list[dict]) -> RuntimePaths:
    proj = project(root)
    for n, step in enumerate(steps):
        d = proj.mifal_dir / "runtime" / str(n + 1) / "runs" / "1"
        d.mkdir(parents=True, exist_ok=True)
        (d / "run.json").write_text(json.dumps({"steps": [step]}), encoding="utf-8")
    return RuntimePaths(proj)


def planner(model: str, cost: float, minutes: float, effort: str | None = "high", started: str = "2026-12-01T10:00:00+00:00") -> dict:
    return {"role": "planner", "node_type": "agent", "model": model, "effort": effort, "cost_usd": cost, "duration_ms": int(minutes * 60000), "started_at": started}


def test_history_with_five_or_more_steps_of_the_model_and_effort_is_the_average_of_them(tmp_path):
    paths = write(tmp_path, [planner(SONNET, 1.0, 6), planner(SONNET, 2.0, 8)] * 3 + [planner(OPUS, 3.0, 20)] * 5)
    rows = lab_estimate.samples(paths)
    est = lab_estimate.estimate(rows, (SONNET, "high"), (OPUS, "high"), 20)
    assert est["sides"]["a"] == {"basis": "history", "usd": 1.5, "minutes": 7.0, "samples": 6}
    assert est["sides"]["b"] == {"basis": "history", "usd": 3.0, "minutes": 20.0, "samples": 5}
    assert est["usd"] == pytest.approx((1.5 + 3.0) * 20) and est["hours"] == pytest.approx((7 + 20) * 20 / 60, abs=0.05)
    assert est["text"].startswith("about $90 and 9 hours") and "11 past Planner steps" in est["text"]


def test_few_steps_of_a_model_fall_back_to_the_price_ratio_and_say_so(tmp_path):
    paths = write(tmp_path, [planner(SONNET, 1.0, 10)] * 6)
    est = lab_estimate.estimate(lab_estimate.samples(paths), (SONNET, "high"), (OPUS, "high"), 10)
    assert est["sides"]["a"]["basis"] == "history" and est["sides"]["b"]["basis"] == "price_ratio"
    assert est["sides"]["b"]["usd"] == pytest.approx(2.0) and est["sides"]["b"]["samples"] == 0  # Opus costs twice Sonnet per token
    assert est["usd"] == pytest.approx(30.0) and "price ratio" in est["text"] and "fewer than 5" in est["text"]


def test_the_effort_is_part_of_the_match(tmp_path):
    paths = write(tmp_path, [planner(SONNET, 1.0, 10, effort="medium")] * 6)
    est = lab_estimate.estimate(lab_estimate.samples(paths), (SONNET, "high"), (SONNET, "medium"), 10)
    assert est["sides"]["a"]["basis"] == "price_ratio" and est["sides"]["b"]["basis"] == "history"


def test_only_the_last_thirty_steps_count_and_other_roles_and_free_steps_do_not(tmp_path):
    steps = [planner(SONNET, 9.0, 1, started=f"2026-11-{d:02d}T10:00:00+00:00") for d in range(1, 11)]  # old and dear
    steps += [planner(SONNET, 1.0, 10, started=f"2026-12-{d:02d}T10:00:00+00:00") for d in range(1, 31)]
    steps += [{**planner(SONNET, 50.0, 1), "role": "coder"}, planner(SONNET, 0.0, 5), planner("some-custom-model", 5.0, 5)]
    est = lab_estimate.estimate(lab_estimate.samples(write(tmp_path, steps)), (SONNET, "high"), (SONNET, "high"), 10)
    assert est["sides"]["a"]["usd"] == 1.0 and est["sides"]["a"]["samples"] == 30


def test_no_past_steps_means_no_numbers_and_the_text_says_so(tmp_path):
    est = lab_estimate.estimate(lab_estimate.samples(write(tmp_path, [])), (SONNET, "high"), (OPUS, "high"), 20)
    assert (est["usd"], est["hours"]) == (None, None) and est["sides"]["a"]["basis"] == "none"
    assert est["text"].startswith("no estimate")


def test_the_estimate_of_a_row_resolves_the_defaults_of_the_repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    engine = make_engine(tmp_path / "db.sqlite")
    create_tables(engine)
    write(root, [planner(SONNET, 1.0, 10, effort="medium")] * 6)
    row = lab.create(engine, REPO, body(change={"field": "planner_model", "a": "sonnet", "b": "opus"}, tickets=10, looks=[10]), "owner")
    est = lab_estimate.for_row(project(root), row)
    assert est is not None and est["sides"]["a"]["basis"] in ("history", "price_ratio") and est["usd"] is not None
    assert lab_estimate.for_row(project(root), lab.create(engine, REPO, {"question": "Is it?"}, "owner")) is None  # nothing to read yet
