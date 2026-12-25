"""What the owner sees before a draft goes to approval (#1462): the cost, the chance of finding the difference, the Trials so far and an
earlier experiment with the same blocks. Every word comes from the server."""

from __future__ import annotations

import pytest
from lab_helpers import REPO, FakeRunner, body, install, project

from mifal import lab, lab_before
from mifal.cli_style import lab_power
from mifal.db import LabExperimentRow, create_tables, make_engine


@pytest.fixture
def engine(tmp_path):
    e = make_engine(tmp_path / "repo.db")
    create_tables(e)
    yield e
    e.dispose()


@pytest.fixture
def proj(tmp_path):
    return project(tmp_path)


@pytest.fixture(autouse=True)
def runner(monkeypatch) -> FakeRunner:
    return install(monkeypatch)


def make(engine, **kw) -> LabExperimentRow:
    return lab.get_row(engine, lab.create(engine, REPO, body(**kw), "owner").id)


def test_the_power_is_one_rule_for_the_page_and_the_cli(engine):
    share = lab_before.power_of("file_match", 20, 0.1, [10, 20])
    assert share is not None and 0 < share < 1
    assert lab_power({"state": "draft", "main_measure": "file_match", "tickets": 20, "min_difference": 0.1, "looks": [10, 20]}) == share
    more = lab_before.power_of("file_match", 60, 0.1, [10, 20, 30])
    assert more > share  # more tickets find it more often


@pytest.mark.parametrize("args", [("nothing_known", 20, 0.1), ("file_match", 20, None), ("file_match", 20, 0), ("file_match", "20", 0.1), ("file_match", True, 0.1)])
def test_the_power_is_null_when_it_does_not_apply(args):
    assert lab_before.power_of(*args) is None


def test_the_facts_of_a_draft_with_no_history(engine, proj):
    b = lab_before.before(proj, engine, make(engine, min_difference=0.1))
    assert b["budget_usd"] == 40 and b["power"] is not None and "about" in b["power_text"] and "of 100 Trials" in b["power_text"]
    assert b["trials_text"] == lab_before.NO_TRIALS_TEXT and b["count"]["counted"] == 0 and b["earlier"] is None
    assert b["estimate"]["usd"] is None and "no estimate" in b["estimate"]["text"]


def test_without_a_smallest_difference_the_chance_is_not_known_and_says_why(engine, proj):
    row = make(engine)
    row.min_difference = None
    b = lab_before.before(proj, engine, row)
    assert b["power"] is None and "no smallest difference was chosen" in b["power_text"]


def test_the_trials_so_far_and_the_earlier_experiment_with_the_same_blocks(engine, proj):
    done = make(engine).id
    lab.submit(engine, REPO, done, "owner")
    lab.approve(engine, REPO, done, "owner")
    lab.finish(engine, done, "no_difference_seen", {}, "lab")
    new = make(engine, question="Is it so again?")
    b = lab_before.before(proj, engine, new)
    assert b["count"]["counted"] == 1 and "1 Trial counted" in b["trials_text"]
    assert b["earlier"]["id"] == done and b["earlier"]["verdict"] == "no_difference_seen" and "no difference seen" in b["earlier"]["text"]


def test_a_self_check_has_no_real_difference_to_find(engine, proj):
    row = lab.get_row(engine, lab.create(engine, REPO, {"template": "same-against-same"}, "owner").id)
    b = lab_before.before(proj, engine, row)
    assert b["power"] is None and "self-check" in b["power_text"]
