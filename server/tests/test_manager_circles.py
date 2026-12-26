"""The manager notices circles (#1486, docs/manager.md, "What is detected"): the recorded cases of 25 Dec 2026, and what
must raise nothing. No model, no sleep: the manager's clock is a fake and the runs are the recorded ones."""

from __future__ import annotations

import pytest
from manager_circles_helpers import at, recorded, write_gathering_workflow, write_recorded, write_steps
from test_manager_detect import Clock, issue, problems, turn_on  # noqa: F401
from test_manager_loop import ctx, rt  # noqa: F401  (fixtures)

from mifal.runtime.manager import circles, detect, store
from mifal.runtime.manager.sweep import sweep_once


def cause_cards(ctx, kind: str = "loop"):
    return [p for p in problems(ctx, kind) if store.data_of(p).get("cause_card")]


def sweep_at(rt, hms: str):
    rt.manager_clock.now = at(hms)
    return sweep_once(rt)


@pytest.fixture
def on(ctx):
    turn_on(ctx)
    write_gathering_workflow(ctx)
    return ctx


def detect_ctx(ctx, rt) -> detect.DetectCtx:
    return detect.DetectCtx(repo_id="test", engine=ctx.engine, index=rt.index, now=rt.manager_clock(), free_slots=1, project=ctx.project)


# ---- ticket 1471: the audit went red in every round, with and without test ids -----------------------


def test_1471_the_audit_is_noticed_at_the_second_round_not_the_first(on, rt):
    write_recorded(on, "1471", upto=10)
    sweep_at(rt, "16:20:00")
    assert cause_cards(on) == []  # one red round: nothing yet
    write_recorded(on, "1471", upto=22)
    sweep_at(rt, "17:07:15")  # the second round has just ended
    [card] = cause_cards(on)
    detail = store.data_of(card)
    assert card.ticket == 1471 and detail["tickets"] == [1471] and detail["sigs"] == ["job:phone-audit-run"]
    assert "phone-audit-run" in card.summary and "#1471" in card.summary
    assert any("https://github.com/barakbl/mifal/actions/runs/51811639074" in e for e in detail["evidence"])
    assert detail["rounds"] == 1 and detail["minutes"] == 21  # round 22 ran 21 min 26 s after the first one ended


def test_1471_four_rounds_are_one_cause_with_its_cost(on, rt):
    write_recorded(on, "1471")
    sweep_at(rt, "18:03:00")
    [card] = cause_cards(on)
    detail = store.data_of(card)
    assert detail["rounds"] == 3 and detail["minutes"] == 70  # 21.4 + 24.4 + 23.8 min of the rounds after the first
    assert [c["rounds"] for c in detail["cases"]] == [4]


def test_1471_old_loop_detector_misses_what_the_new_one_sees(on, rt):
    """The audit had no test ids and the summaries differ by commit: `detect_loops` never saw a repeat."""
    write_recorded(on, "1471")
    rt.manager_clock.now = at("18:03:00")
    assert detect.detect_loops(detect_ctx(on, rt)) == []
    sweep_once(rt)
    assert len(cause_cards(on)) == 1


def test_a_circle_is_found_without_the_workflow_file_too(ctx, rt):
    turn_on(ctx)  # no .github/workflows: nothing is dropped as a gathering job, the jobs still repeat
    write_recorded(ctx, "1471")
    sweep_at(rt, "18:03:00")
    assert any(card for card in cause_cards(ctx))


# ---- ticket 1474: the same finding in five rounds -----------------------------------------------------


def test_1474_the_repeated_finding_is_noticed_in_round_two(on, rt):
    write_recorded(on, "1474", upto=13)
    sweep_at(rt, "16:30:00")
    assert cause_cards(on) == []
    write_recorded(on, "1474", upto=25)
    sweep_at(rt, "17:32:00")  # round 2 ended 17:31:54
    [card] = cause_cards(on)
    detail = store.data_of(card)
    assert detail["sigs"] == ["review:1474:n_rev_ui"] and detail["cases"][0]["rounds"] == 2
    assert any("web/e2e/phone-seed.ts" in e for e in detail["evidence"])


def test_1474_all_rounds_and_the_empty_coder_round_are_one_cause(on, rt):
    write_recorded(on, "1474")
    sweep_at(rt, "20:16:00")
    cards = cause_cards(on)
    review = [c for c in cards if "review:1474:n_rev_ui" in store.data_of(c)["sigs"]]
    assert len(review) == 1 and not any("empty:1474" in store.data_of(c)["sigs"] for c in cards)
    detail = store.data_of(review[0])
    assert detail["cases"][0]["rounds"] == 5
    assert any("made no code change" in e for e in detail["evidence"])  # the empty round joined it
    assert detail["minutes"] > 0


def test_1474_the_old_detector_sees_nothing(on, rt):
    write_recorded(on, "1474")
    rt.manager_clock.now = at("20:16:00")
    assert detect.detect_loops(detect_ctx(on, rt)) == []


def test_an_empty_coder_round_alone_is_a_circle(on, rt):
    raws = [s for s in recorded("1474")["steps"] if s["id"] in ("52-coder", "60-ui-review")]
    raws = [{**s, "verdict": {"findings": []}} if s["role"] == "reviewer" else s for s in raws]
    issue(on, 1474)
    write_steps(on, 1474, 2, raws)
    sweep_at(rt, "20:16:00")
    [card] = cause_cards(on)
    assert store.data_of(card)["sigs"] == ["empty:1474"]


# ---- twice out of time ---------------------------------------------------------------------------


def _timeout(index: int, node: str, summary: str, check_kind: str | None, start: str, end: str) -> dict:
    return {"index": index, "id": f"{index:02d}-{node}", "node_id": node, "node_type": "check", "name": node, "check_kind": check_kind,
            "status": "failed", "started_at": start, "finished_at": end, "summary": summary}


def test_ci_that_runs_out_of_time_twice_is_a_circle_once_is_not(on, rt):
    one = _timeout(3, "n_ci", "CI did not finish on a7541a4 within 60 minutes: 12 of 13 done", "ci", "2026-12-25T10:00:00+00:00", "2026-12-25T11:00:00+00:00")
    two = _timeout(6, "n_ci", "CI did not finish on b8f5ff1 within 60 minutes: 12 of 13 done", "ci", "2026-12-25T11:10:00+00:00", "2026-12-25T12:10:00+00:00")
    issue(on, 7)
    write_steps(on, 7, 1, [one])
    sweep_at(rt, "11:05:00")
    assert cause_cards(on) == []
    write_steps(on, 7, 1, [one, two])
    sweep_at(rt, "12:11:00")
    [card] = cause_cards(on)
    assert store.data_of(card)["sigs"] == ["timeout:ci"] and store.data_of(card)["minutes"] == 60


def test_a_local_check_that_times_out_twice_is_a_circle(on, rt):
    a = _timeout(3, "n_tests", "Timed out after 600s", None, "2026-12-25T10:00:00+00:00", "2026-12-25T10:10:00+00:00")
    b = _timeout(6, "n_tests", "Timed out after 600s", None, "2026-12-25T10:20:00+00:00", "2026-12-25T10:30:00+00:00")
    issue(on, 8)
    write_steps(on, 8, 1, [a, b])
    sweep_at(rt, "10:31:00")
    [card] = cause_cards(on)
    assert store.data_of(card)["sigs"] == ["timeout:n_tests"]


# ---- what raises nothing -------------------------------------------------------------------------------


def _ci(index: int, hour: int, ids: list[str], jobs: str) -> dict:
    head = f"{index:040x}"
    summary = f"CI failed on {head[:7]}: " + (", ".join(ids) if ids else f"failed jobs: {jobs}")
    return {"index": index, "id": f"{index:02d}-github-ci", "node_id": "n_ci", "node_type": "check", "name": "GitHub CI", "check_kind": "ci",
            "status": "failed", "started_at": f"2026-12-25T{hour:02d}:00:00+00:00", "finished_at": f"2026-12-25T{hour:02d}:30:00+00:00",
            "summary": summary, "ci_heads": [head], "new_failed_tests": ids,
            "result": {"status": "fail", "summary": summary, "details": {"head": head, "failed_jobs": jobs}}}


def test_new_test_ids_in_every_round_are_progress_not_a_circle(on, rt):
    jobs = "test, server (1), server (2)"
    rounds = [_ci(1, 8, ["tests/a.py::t1", "tests/a.py::t2"], jobs), _ci(2, 9, ["tests/b.py::t3", "tests/b.py::t4"], jobs),
              _ci(3, 10, ["tests/c.py::t5", "tests/c.py::t6"], jobs)]
    issue(on, 9)
    write_steps(on, 9, 1, rounds)
    sweep_at(rt, "11:00:00")
    assert cause_cards(on) == []


def test_a_shrinking_set_of_ids_is_progress(on, rt):
    jobs = "test, server (1), server (2)"
    rounds = [_ci(1, 8, ["tests/a.py::t1", "tests/a.py::t2", "tests/a.py::t3"], jobs), _ci(2, 9, ["tests/a.py::t2", "tests/a.py::t3"], jobs),
              _ci(3, 10, ["tests/a.py::t3"], "test, server (1)")]
    issue(on, 9)
    write_steps(on, 9, 1, rounds)  # three failures, then two, then one: fewer every round
    sweep_at(rt, "11:00:00")
    assert cause_cards(on) == []


def test_the_same_test_red_twice_is_a_circle_even_with_ids(on, rt):
    jobs = "test, server (1)"
    rounds = [_ci(1, 8, ["tests/a.py::t1"], jobs), _ci(2, 9, ["tests/a.py::t1"], jobs)]
    issue(on, 9)
    write_steps(on, 9, 1, rounds)
    sweep_at(rt, "10:00:00")
    [card] = cause_cards(on)
    assert store.data_of(card)["sigs"] == ["test:tests/a.py::t1"]


def test_a_finding_the_coder_worked_on_is_not_a_circle(on, rt):
    raws = [dict(s) for s in recorded("1474")["steps"] if s["index"] in (13, 17, 25)]
    raws[1]["diff_files"] = ["web/e2e/phone-seed.ts", "web/src/features/inbox/InboxRow.tsx"]  # the Coder touched both files
    issue(on, 1474)
    write_steps(on, 1474, 2, raws)
    sweep_at(rt, "17:32:00")
    assert cause_cards(on) == []


def test_a_ticket_that_waits_for_the_owner_gives_no_new_signal(on, rt):
    write_recorded(on, "1474", status="waiting")
    sweep_at(rt, "20:16:00")
    assert cause_cards(on) == []


def test_a_card_that_exists_stays_while_the_ticket_waits(on, rt):
    write_recorded(on, "1471", upto=22)
    sweep_at(rt, "17:07:15")
    [card] = cause_cards(on)
    write_recorded(on, "1471", upto=22, status="waiting")
    sweep_at(rt, "17:20:00")
    assert [(c.key, c.state) for c in cause_cards(on)] == [(card.key, "open")]


# ---- two tickets, one cause ------------------------------------------------------------------------------


def test_two_tickets_held_up_by_the_same_cause_give_one_card_with_both(on, rt):
    write_recorded(on, "1471", upto=22)
    write_recorded(on, "1474", upto=9)  # red once with the audit: it joins 1471's cause by its signature
    sweep_at(rt, "17:07:15")
    cards = cause_cards(on)
    assert len(cards) == 1
    detail = store.data_of(cards[0])
    assert sorted(detail["tickets"]) == [1471, 1474] and "#1471 and #1474" in cards[0].summary
    also = [c for c in detail["cases"] if c["ticket"] == 1474]
    assert also and also[0]["also_hit"] is True
    sweep_at(rt, "17:08:15")  # the next pass updates the same row
    assert [c.key for c in cause_cards(on)] == [cards[0].key]


def test_a_ticket_whose_ids_explain_every_red_job_does_not_join(on, rt):
    write_recorded(on, "1471", upto=22)
    raws = [_ci(5, 9, ["tests/x.py::a", "tests/x.py::b"], "test, server (3), phone-audit-run (webkit)")]
    issue(on, 55)
    write_steps(on, 55, 1, raws)
    sweep_at(rt, "17:07:15")
    assert sorted(store.data_of(cause_cards(on)[0])["tickets"]) == [1471]


def test_split_jobs_and_names():
    assert circles.split_jobs("test, phone-audit, server (4), phone-audit-run (webkit)") == [
        "test", "phone-audit", "server (4)", "phone-audit-run (webkit)"]
    assert circles.split_jobs("a (x, y), b") == ["a (x, y)", "b"]
    assert circles.base_name("server (4)") == "server" and circles.base_name("lint") == "lint"


def test_the_step_helper_reads_what_a_resumed_run_carries_over_once(on, rt):
    """A resumed run carries earlier steps with their old start times: they are one round, not two."""
    data = recorded("1471")
    issue(on, 1471)
    first = data["steps"][:1]
    write_steps(on, 1471, 1, first)
    write_steps(on, 1471, 2, first)  # the resume carried the same step over
    sweep_at(rt, "17:00:00")
    assert cause_cards(on) == []


# ---- a job red in rounds that are not next to each other; what expires ----------------------------------


def test_a_job_red_in_rounds_one_and_three_is_a_circle(on, rt):
    rounds = [_ci(1, 8, [], "lint-x"), _ci(2, 9, [], "build-y"), _ci(3, 10, [], "lint-x")]
    issue(on, 9)
    write_steps(on, 9, 1, rounds)
    sweep_at(rt, "11:00:00")
    [card] = cause_cards(on)
    assert store.data_of(card)["sigs"] == ["job:lint-x"] and store.data_of(card)["cases"][0]["rounds"] == 2


def test_a_finding_repeated_once_and_then_approved_is_not_a_circle(on, rt):
    steps = [dict(s) for s in recorded("1474")["steps"] if s["index"] in (13, 25)]
    approved = {**steps[1], "index": 26, "id": "26-ui-review", "started_at": "2026-12-25T17:40:00+00:00",
                "finished_at": "2026-12-25T17:45:00+00:00", "verdict": {"verdict": "approved", "findings": []}}
    issue(on, 1474)
    write_steps(on, 1474, 2, steps)
    sweep_at(rt, "17:32:00")
    assert len(cause_cards(on)) == 1  # noticed at the second time, as recorded
    write_steps(on, 1474, 2, [*steps, approved])
    other = sweep_at(rt, "17:46:00")
    assert not [p for p in other if p.kind == "loop" and "review:1474:n_rev_ui" in store.data_of(p).get("sigs", [])]


def test_an_empty_coder_round_followed_by_a_round_with_a_commit_is_not_a_circle(on, rt):
    steps = [s for s in recorded("1474")["steps"] if s["id"] in ("52-coder", "60-ui-review")]
    steps = [{**s, "verdict": {"findings": []}} if s.get("role") == "reviewer" else s for s in steps]
    later = {**steps[0], "index": 70, "id": "70-coder", "started_at": "2026-12-25T20:20:00+00:00",
             "finished_at": "2026-12-25T20:30:00+00:00", "commit": "abc1234", "diff_files": ["a.py"]}
    issue(on, 1474)
    write_steps(on, 1474, 2, [*steps, later])
    sweep_at(rt, "20:40:00")
    assert cause_cards(on) == []


def test_a_check_that_timed_out_and_then_passed_is_not_a_circle(on, rt):
    a = _timeout(3, "n_tests", "Timed out after 600s", None, "2026-12-25T10:00:00+00:00", "2026-12-25T10:10:00+00:00")
    b = _timeout(6, "n_tests", "Timed out after 600s", None, "2026-12-25T10:20:00+00:00", "2026-12-25T10:30:00+00:00")
    ok = {**b, "index": 9, "id": "09-n_tests", "status": "succeeded", "summary": "Tests passed",
          "started_at": "2026-12-25T10:40:00+00:00", "finished_at": "2026-12-25T10:45:00+00:00"}
    issue(on, 8)
    write_steps(on, 8, 1, [a, b, ok])
    sweep_at(rt, "10:50:00")
    assert cause_cards(on) == []


def test_a_cancelled_ticket_raises_no_circle(on, rt):
    write_recorded(on, "1471", status="cancelled")
    sweep_at(rt, "18:03:00")
    assert cause_cards(on) == []
