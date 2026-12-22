"""Issue #1309: the verdict of each Planner tip, by rule, and the owner's corrections."""

from __future__ import annotations

import pytest
from api_helpers import R, ctx_of
from tip_helpers import make_run

from mifal import dashboard_effort, tip_verdict
from mifal.runtime.paths import RuntimePaths


@pytest.fixture(autouse=True)
def _fresh_caches():
    dashboard_effort.clear_cache()
    yield
    dashboard_effort.clear_cache()


def verdict_of(client, **kw) -> dict:
    ctx = ctx_of(client)
    make_run(ctx, 1, **kw)
    rows = client.get(f"{R}/tip-report").json()["rows"]
    assert len(rows) == 1
    return rows[0]


EASY = {"tip": ("sonnet", "medium"), "group": "easy", "ran": "medium"}
HARD_MED = {"tip": ("opus", "high"), "group": "medium", "ran": "medium"}
HARD_HIGH = {"tip": ("opus", "high"), "group": "high", "ran": "high"}


def test_easy_tip_and_three_rounds_is_too_low(client):
    row = verdict_of(client, causes=("check", "review"), **EASY)
    assert row["verdict"] == "too_low" and row["counted_rounds"] == 3
    assert [r["kind"] for r in row["rounds"]] == ["base", "check", "review"]
    assert "Run tests" in row["rounds"][1]["text"] and "The retry loop never ends" in row["rounds"][2]["text"]
    assert "3 rounds" in row["reason"] and row["tip"] == "sonnet · medium" and row["why"] == "because"


def test_easy_tip_and_a_failure_caused_by_the_code_is_too_low(client):
    row = verdict_of(client, status="failed", error="check_failed", **EASY)
    assert row["verdict"] == "too_low" and "failed because of its code" in row["reason"]


def test_hard_tip_on_medium_and_one_round_is_too_high(client):
    row = verdict_of(client, **HARD_MED)
    assert row["verdict"] == "too_high" and "one round was enough" in row["reason"]


@pytest.mark.parametrize("causes", [(), ("check",)])
def test_easy_tip_and_one_or_two_rounds_is_right(client, causes):
    assert verdict_of(client, causes=causes, **EASY)["verdict"] == "right"


def test_hard_tip_on_medium_and_two_rounds_is_right(client):
    row = verdict_of(client, causes=("review",), **HARD_MED)
    assert row["verdict"] == "right" and "2 rounds" in row["reason"]


def test_hard_tip_on_high_cannot_be_told(client):
    row = verdict_of(client, **HARD_HIGH)
    assert row["verdict"] == "cant_tell" and "nobody knows how medium would have done" in row["reason"]


def test_an_owner_change_cannot_be_told(client):
    row = verdict_of(client, changed=True, **EASY)
    assert row["verdict"] == "cant_tell" and "owner changed" in row["reason"]


def test_a_cancelled_run_cannot_be_told(client):
    assert verdict_of(client, status="cancelled", causes=("check", "check"), **EASY)["verdict"] == "cant_tell"


# ---- rounds that do not count: each would be Too low if it counted


@pytest.mark.parametrize("cause,kind", [("flaky", "flaky"), ("env", "environment"), ("limit", "limit")])
def test_a_round_for_a_flaky_test_the_environment_or_a_limit_does_not_count(client, cause, kind):
    row = verdict_of(client, causes=(cause, cause), **EASY)
    assert row["verdict"] == "right" and row["counted_rounds"] == 1
    assert [r["counts"] for r in row["rounds"]] == [True, False, False] and row["rounds"][1]["kind"] == kind


@pytest.mark.parametrize("feedback", ["conflict", "sendback"])
def test_a_merge_conflict_or_the_owners_new_wish_does_not_count(client, feedback):
    row = verdict_of(client, causes=("check", "check"), feedback=feedback, **EASY)
    assert row["rounds"][0]["counts"] is False and row["rounds"][0]["kind"] == feedback
    assert row["counted_rounds"] == 2 and row["verdict"] == "right"


def test_the_same_rounds_count_without_those_causes(client):
    assert verdict_of(client, causes=("check", "check"), **EASY)["verdict"] == "too_low"


def test_a_failure_for_the_environment_is_not_the_codes(client):
    row = verdict_of(client, status="failed", error="environment", **EASY)
    assert row["verdict"] == "right"


# ---- the owner's correction


def test_a_correction_wins_is_kept_with_its_note_and_can_be_taken_back(client):
    ctx = ctx_of(client)
    make_run(ctx, 1, causes=("check", "check"), **EASY)
    row = lambda: client.get(f"{R}/tip-report").json()["rows"][0]  # noqa: E731
    assert row()["verdict"] == "too_low"
    assert client.put(f"{R}/tip-verdicts/1/1", json={"verdict": "right", "note": "the ticket was unclear, not hard"}).status_code == 200
    got = row()
    assert got["verdict"] == "right" and got["rule_verdict"] == "too_low"
    assert got["correction"]["note"] == "the ticket was unclear, not hard"
    assert client.get(f"{R}/tip-report").json()["counts"]["right"] == 1
    assert client.delete(f"{R}/tip-verdicts/1/1").status_code == 204
    assert row()["verdict"] == "too_low" and row()["correction"] is None
    assert client.delete(f"{R}/tip-verdicts/1/1").status_code == 404


def test_a_correction_needs_a_known_verdict(client):
    assert client.put(f"{R}/tip-verdicts/1/1", json={"verdict": "great"}).status_code == 422


def test_runs_without_a_tip_or_still_running_have_no_row(client):
    ctx = ctx_of(client)
    make_run(ctx, 1, status="running", **EASY)
    assert client.get(f"{R}/tip-report").json()["rows"] == []
    assert tip_verdict.counts([]) == {"too_low": 0, "too_high": 0, "right": 0, "cant_tell": 0}
    assert RuntimePaths(ctx.project)
