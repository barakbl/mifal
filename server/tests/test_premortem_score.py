"""Premortem scoring (#1051): the signs a ticket's run files show (one test per sign), hit / false alarm / blind spot /
`prevented?` rows in the suggestion ledger, the scoreboard's lift over the repo's usual rate, and the track record that
goes back into the prompt. Run files are built in the test; the clock is the `now` argument."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone

import pytest
from sqlmodel import Session, select

from mifal import premortem, premortem_score
from mifal.db import IssueRow, PremortemRiskRow, SuggestionRow, create_tables, make_engine
from mifal.runtime.manager import ledger
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.runindex import RunIndex, save_record
from mifal.schemas import (
    PREMORTEM_SIGNS, FeedbackRef, PrRef, RunError, RunRecord, StepRecord, StepReview, VerifyInfo,
)

BASE = datetime(2026, 6, 1, tzinfo=timezone.utc)
NOW = BASE + timedelta(days=60)
T = "200"


def _iso(i: int) -> str:
    return (BASE + timedelta(hours=i)).isoformat()


def _step(i: int, **kw) -> StepRecord:
    base = dict(id=f"{i:02d}-x", index=i, node_id=f"n{i}", node_type="agent", node_name="x", status="succeeded")
    return StepRecord(**{**base, **kw})


def _run(ticket=T, seq=1, status="succeeded", kind="issue", steps=None, error=None, feedback=None, pr=None, at=0, verify=None):
    return RunRecord(
        ticket=ticket, seq=seq, kind=kind, status=status, created_at=_iso(at), started_at=_iso(at), steps=steps or [],
        error=RunError(reason=error, message="m") if error else None, pr=pr, verify=verify,
        feedback=FeedbackRef(kind=feedback, pr_number=1, review_id=1, reviewer="r", submitted_at=_iso(at)) if feedback else None,
    )


def _engine(project, records):
    engine = make_engine(project.db_path)
    create_tables(engine)
    idx = RunIndex(project, engine)
    for r in records:
        save_record(RuntimePaths(project), r)
        idx.upsert(r)
    return engine


def _stage(project, ticket, category, n=1):
    folder = RuntimePaths(project).merge_stages_dir(ticket)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{n}.json").write_text(json.dumps({"n": n, "status": "failed", "pr": 5, "category": category}), encoding="utf-8")


def _risks(engine, *signs, issue=200, sha="abc", prevention="Run it first"):
    with Session(engine) as s:
        for i, sign in enumerate(signs):
            s.add(PremortemRiskRow(
                issue=issue, model="m", prompt_sha=sha, risk=f"risk {sign}", likelihood="medium", sign=sign,
                prevention=prevention, created_at=BASE + timedelta(seconds=i),
            ))
        s.commit()


def _rows(engine, issue=200):
    with Session(engine) as s:
        return list(s.exec(select(SuggestionRow).where(SuggestionRow.role == "premortem", SuggestionRow.ticket == issue)).all())


def _outcomes(engine, issue=200):
    return sorted((r.kind, r.outcome) for r in _rows(engine, issue))


FAILED = dict(node_type="check", status="failed")

# ---- the signs: one test per sign ----------------------------------------------------------------------------------


@pytest.mark.parametrize("sign, records, stage", [
    ("planner_question", [_run(steps=[_step(1, review=StepReview(kind="questions", status="answered"))])], None),
    ("check_failed:tests", [_run(steps=[_step(1, check_kind="test", **FAILED)])], None),
    ("check_failed:lint", [_run(steps=[_step(1, check_kind="lint", **FAILED)])], None),
    ("check_failed:typecheck", [_run(steps=[_step(1, check_kind="typecheck", **FAILED)])], None),
    ("check_failed:e2e", [_run(steps=[_step(1, check_kind="test", node_name="E2E", **FAILED)])], None),
    ("check_failed:other", [_run(steps=[_step(1, check_kind="build", **FAILED)])], None),
    ("review_blocking", [_run(steps=[_step(1, role="reviewer", verdict="request_changes")])], None),
    ("send_back", [_run(), _run(seq=2, kind="feedback", feedback="sendback", at=1)], None),
    ("merge_conflict", [_run()], "conflict"),
    ("environment", [_run(steps=[_step(1, failure_category="environment")])], None),
    ("timeout", [_run(status="failed", error="limit:turns")], None),
    ("flaky_test", [_run(steps=[_step(1, flaky_known=["t::a"])])], None),
])
def test_a_ticket_shows_the_sign(project, sign, records, stage):
    engine = _engine(project, records)
    if stage:
        _stage(project, T, stage)
    assert sign in premortem_score.ticket_signs(project, engine, T, NOW)


def test_a_clean_ticket_shows_no_sign_and_another_stage_category_is_not_a_conflict(project):
    engine = _engine(project, [_run()])
    _stage(project, T, "tests")
    assert premortem_score.ticket_signs(project, engine, T, NOW) == set()


def _merged(days_ago_of_now=1):
    return PrRef(number=5, url="u", state="merged", merged_at=(NOW - timedelta(days=days_ago_of_now)).isoformat())


def _verify(status, at, **kw):
    return _run(ticket="v1", kind="verify", status=status, at=at, verify=VerifyInfo(sha="s", pr=5, **kw))


def test_after_merge_a_failed_prod_verify_within_7_days(project):
    merged = PrRef(number=5, url="u", state="merged", merged_at=_iso(10))
    engine = _engine(project, [_run(pr=merged), _verify("failed", 20)])
    assert "after_merge" in premortem_score.ticket_signs(project, engine, T, NOW)


def test_after_merge_a_revert_pr_of_the_verify_run(project):
    merged = PrRef(number=5, url="u", state="merged", merged_at=_iso(10))
    engine = _engine(project, [_run(pr=merged), _verify("succeeded", 20, revert_pr=9)])
    assert "after_merge" in premortem_score.ticket_signs(project, engine, T, NOW)


def test_after_merge_a_verify_failure_after_7_days_is_not_the_merges(project):
    merged = PrRef(number=5, url="u", state="merged", merged_at=_iso(10))
    engine = _engine(project, [_run(pr=merged), _verify("failed", 10 + 8 * 24)])
    assert "after_merge" not in premortem_score.ticket_signs(project, engine, T, NOW)


def test_after_merge_a_verify_feedback_run(project):
    engine = _engine(project, [_run(), _run(seq=2, kind="feedback", feedback="verify", at=2)])
    assert "after_merge" in premortem_score.ticket_signs(project, engine, T, NOW)


def test_a_send_back_run_counts_with_its_first_run(project):
    engine = _engine(project, [
        _run(steps=[_step(1, check_kind="lint", **FAILED)]), _run(seq=2, kind="feedback", feedback="sendback", at=1),
    ])
    assert premortem_score.ticket_signs(project, engine, T, NOW) == {"check_failed:lint", "send_back"}


# ---- the rows ------------------------------------------------------------------------------------------------------


def test_a_hit_a_false_alarm_and_a_blind_spot(project):
    engine = _engine(project, [_run(steps=[_step(1, check_kind="lint", **FAILED), _step(2, failure_category="environment")])])
    _risks(engine, "check_failed:lint", "merge_conflict")
    assert premortem_score.score_ticket(project, engine, 200, NOW) == 3
    assert _outcomes(engine) == [
        ("check_failed:lint", "hit"), ("environment", "blind_spot"), ("merge_conflict", "false_alarm"),
    ]
    blind = next(r for r in _rows(engine) if r.outcome == "blind_spot")
    assert json.loads(blind.options_json) == [] and blind.recommended is None and blind.model == "m"
    hit = next(r for r in _rows(engine) if r.outcome == "hit")
    assert json.loads(hit.options_json)[0]["risk"] == "risk check_failed:lint" and hit.outcome_at == NOW.isoformat()


def test_a_sign_that_comes_after_the_first_run_turns_a_false_alarm_into_a_hit(project):
    engine = _engine(project, [_run()])
    _risks(engine, "merge_conflict", "send_back")
    assert premortem_score.score_ticket(project, engine, 200, NOW) == 2
    assert _outcomes(engine) == [("merge_conflict", "false_alarm"), ("send_back", "false_alarm")]
    _stage(project, T, "conflict")
    save_record(RuntimePaths(project), _run(seq=2, kind="feedback", feedback="sendback", at=1))
    RunIndex(project, engine).upsert(_run(seq=2, kind="feedback", feedback="sendback", at=1))
    later = NOW + timedelta(days=1)
    assert premortem_score.settle_pending(project, engine, later) == 2
    assert _outcomes(engine) == [("merge_conflict", "hit"), ("send_back", "hit")]
    assert premortem_score.settle_pending(project, engine, later) == 0  # a hit is final


def test_two_scorings_of_one_ticket_at_once_write_each_row_once(project, monkeypatch):
    engine = _engine(project, [_run(steps=[_step(1, check_kind="lint", **FAILED)])])
    _risks(engine, "check_failed:lint", "merge_conflict")
    meet = threading.Barrier(2, timeout=3)
    real = premortem_score._signs_of

    def signs(*a, **k):  # without a lock both scorings reach this point before either one writes
        try:
            meet.wait()
        except threading.BrokenBarrierError:
            pass  # the other scoring is held back by the lock: it comes after this one
        return real(*a, **k)

    monkeypatch.setattr(premortem_score, "_signs_of", signs)
    errors: list[BaseException] = []

    def work() -> None:
        try:
            premortem_score.score_ticket(project, engine, 200, NOW)
        except BaseException as exc:  # noqa: BLE001 - reported by the assertion below
            errors.append(exc)

    threads = [threading.Thread(target=work, name="run-premortem-test") for _ in range(2)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(60)
    assert not any(th.is_alive() for th in threads)
    assert errors == []
    keys = [(r.role, r.problem_key) for r in _rows(engine)]
    assert len(keys) == 2 and len(set(keys)) == 2


def test_scoring_twice_changes_nothing(project):
    engine = _engine(project, [_run()])
    _risks(engine, "check_failed:tests")
    assert premortem_score.score_ticket(project, engine, 200, NOW) == 1
    assert premortem_score.score_ticket(project, engine, 200, NOW + timedelta(days=1)) == 0
    assert len(_rows(engine)) == 1


def test_a_cancelled_run_is_scored_and_a_run_still_going_is_not(project):
    engine = _engine(project, [_run(status="cancelled")])
    _risks(engine, "timeout")
    assert premortem_score.score_ticket(project, engine, 200, NOW) == 1
    engine = _engine(project, [_run(ticket="201", status="succeeded"), _run(ticket="201", seq=2, kind="feedback", status="running")])
    _risks(engine, "timeout", issue=201)
    assert premortem_score.score_ticket(project, engine, 201, NOW) == 0


def test_a_ticket_without_stored_risks_is_not_scored(project):
    engine = _engine(project, [_run(steps=[_step(1, check_kind="lint", **FAILED)])])
    assert premortem_score.score_ticket(project, engine, 200, NOW) == 0 and _rows(engine) == []


def test_a_prevention_that_was_in_the_ticket_is_prevented_not_a_false_alarm(project):
    engine = _engine(project, [_run()])
    _risks(engine, "check_failed:tests", "merge_conflict")
    with Session(engine) as s:
        s.add(IssueRow(number=200, body=f"## {premortem.SECTION_HEADING}\n\n- [medium] r Prevention: Run it first"))
        s.commit()
    premortem_score.score_ticket(project, engine, 200, NOW)
    assert _outcomes(engine) == [("check_failed:tests", "prevented?"), ("merge_conflict", "prevented?")]


def test_an_after_merge_risk_waits_for_the_seven_days_after_the_merge(project):
    engine = _engine(project, [_run(pr=PrRef(number=5, url="u", state="merged", merged_at=NOW.isoformat()))])
    _risks(engine, "after_merge")
    premortem_score.score_ticket(project, engine, 200, NOW + timedelta(days=3))
    assert _outcomes(engine) == [("after_merge", "pending")]
    assert premortem_score.settle_pending(project, engine, NOW + timedelta(days=3)) == 0
    assert premortem_score.settle_pending(project, engine, NOW + timedelta(days=8)) == 1
    assert _outcomes(engine) == [("after_merge", "false_alarm")]


def test_an_after_merge_risk_is_a_hit_as_soon_as_verify_fails(project):
    merged = PrRef(number=5, url="u", state="merged", merged_at=_iso(10))
    engine = _engine(project, [_run(pr=merged), _verify("failed", 12)])
    _risks(engine, "after_merge")
    premortem_score.score_ticket(project, engine, 200, BASE + timedelta(days=1))
    assert _outcomes(engine) == [("after_merge", "hit")]


def test_the_manager_sweep_leaves_premortem_rows_alone(project):
    engine = _engine(project, [_run(pr=PrRef(number=5, url="u", state="merged", merged_at=NOW.isoformat()))])
    _risks(engine, "after_merge")
    premortem_score.score_ticket(project, engine, 200, NOW)
    ledger.sweep(engine, NOW + timedelta(days=30))
    assert _outcomes(engine) == [("after_merge", "pending")]


# ---- the scoreboard and the track record ---------------------------------------------------------------------------


def _ledger(engine, sign, outcome, ticket, at=NOW):
    with Session(engine) as s:
        s.add(SuggestionRow(
            at=at.isoformat(), role="premortem", kind=sign, problem_key=f"premortem:{ticket}:{sign}:{outcome}", ticket=ticket,
            outcome=outcome,
        ))
        s.commit()


def _history(project, merge_conflicts=10):
    """100 finished runs of which `merge_conflicts` showed `merge_conflict` (via a conflict feedback run)."""
    return _engine(project, [
        _run(ticket=str(i), at=i, kind="feedback" if i >= 100 - merge_conflicts else "issue", feedback="conflict" if i >= 100 - merge_conflicts else None)
        for i in range(100)
    ])


def test_the_scoreboard_shows_hit_rate_and_lift_against_the_repos_rate(project):
    engine = _history(project)
    for i in range(4):
        _ledger(engine, "merge_conflict", "hit", 300 + i)
    for i in range(2):
        _ledger(engine, "merge_conflict", "false_alarm", 310 + i)
    _ledger(engine, "environment", "blind_spot", 320)
    board = premortem_score.scoreboard(project, engine, 30, NOW)
    by = {r["sign"]: r for r in board["signs"]}
    mc = by["merge_conflict"]
    assert (mc["predicted"], mc["hits"], mc["false_alarms"]) == (6, 4, 2)
    assert mc["hit_rate"] == {"n": 6, "k": 4, "rate": 0.67, "few": False}
    assert mc["base_rate"] == {"n": 90, "k": 10, "rate": 0.11} and mc["lift"] == 0.56
    assert by["environment"]["blind_spots"] == 1 and by["environment"]["lift"] is None
    assert board["tickets"] == 7


def test_under_five_scored_risks_the_scoreboard_shows_counts_and_no_lift(project):
    engine = _history(project)
    for i in range(3):
        _ledger(engine, "merge_conflict", "hit", 300 + i)
    row = premortem_score.scoreboard(project, engine, 30, NOW)["signs"][0]
    assert row["hit_rate"]["few"] is True and row["hit_rate"]["k"] == 3 and row["lift"] is None


def test_prevented_rows_are_neither_hits_nor_false_alarms(project):
    engine = _history(project)
    _ledger(engine, "merge_conflict", "prevented?", 300)
    row = premortem_score.scoreboard(project, engine, 30, NOW)["signs"][0]
    assert (row["prevented"], row["hits"], row["false_alarms"], row["hit_rate"]["n"]) == (1, 0, 0, 0)


def test_the_manager_scoreboard_does_not_count_premortem_rows(project):
    engine = _history(project)
    _ledger(engine, "merge_conflict", "hit", 300)
    assert ledger.scoreboard(engine, 30, NOW)["kinds"] == []


def _scored(engine, tickets):
    for i in range(tickets):
        _ledger(engine, "merge_conflict", "hit" if i < 6 else "false_alarm", 400 + i)
    for i in range(2):
        _ledger(engine, "environment", "blind_spot", 500 + i)


def test_the_track_record_comes_with_ten_scored_tickets_not_nine(project):
    engine = _history(project)
    _scored(engine, 7)  # 7 + 2 blind-spot tickets = 9
    assert premortem_score.track_record_section(project, engine, NOW) == ""
    _ledger(engine, "environment", "blind_spot", 502)
    text = premortem_score.track_record_section(project, engine, NOW)
    assert "10 scored tickets" in text
    assert "`merge_conflict`: 6 of 7 hits, against 11% of all runs" in text
    assert "`environment` x3" in text and len(text) <= premortem_score.TRACK_RECORD_LIMIT


def test_a_sign_that_mostly_did_not_happen_is_over_called(project):
    engine = _history(project)
    for i in range(10):
        _ledger(engine, "timeout", "hit" if i < 1 else "false_alarm", 600 + i)
    text = premortem_score.track_record_section(project, engine, NOW)
    assert "over-call" in text and "`timeout`: 1 of 10 hits" in text.split("over-call")[1]


def test_the_track_record_is_capped(project):
    engine = _history(project)
    _scored(engine, 12)
    for sign in PREMORTEM_SIGNS:
        for i in range(6):
            _ledger(engine, sign, "false_alarm", 700 + i)
    assert len(premortem_score.track_record_section(project, engine, NOW)) <= premortem_score.TRACK_RECORD_LIMIT


# ---- the engine hook -----------------------------------------------------------------------------------------------


def test_a_finished_run_scores_the_premortem_of_its_ticket(tmp_path):
    import asyncio

    from engine_stubs import Harness

    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        _risks(h.rt.engine, "merge_conflict", issue=n)
        await h.run_to_idle()  # waits for the side jobs too, so the scoring job is done
        outcomes = _outcomes(h.rt.engine, n)
        await h.rt.stop()  # nothing is left running
        return outcomes

    assert asyncio.run(main()) == [("merge_conflict", "false_alarm")]


# ---- after the merge: a revert or red main on the base branch ---------------------------------------------------------


def _base_repo(project, commits):
    """A git repo at the project root whose `main` has `commits`: (subject, hours after BASE)."""
    import subprocess

    def git(*args, when=None):
        env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
               "PATH": __import__("os").environ["PATH"], "HOME": str(project.root)}
        if when:
            env["GIT_COMMITTER_DATE"] = env["GIT_AUTHOR_DATE"] = when
        subprocess.run(["git", *args], cwd=project.root, env=env, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    shas = []
    for subject, hours in commits:
        git("commit", "-q", "--allow-empty", "-m", subject, when=_iso(hours))
        shas.append(subprocess.run(["git", "rev-parse", "HEAD"], cwd=project.root, capture_output=True, text=True,
                                   check=True).stdout.strip())
    return shas


def _merged_ticket(project):
    merged = PrRef(number=5, url="u", state="merged", merged_at=_iso(10))
    return _engine(project, [_run(pr=merged)])


def test_after_merge_a_revert_commit_on_the_base_within_7_days(project):
    engine = _merged_ticket(project)
    _base_repo(project, [("Add it (#5)", 10), ('Revert "Add it (#5)"', 30)])
    assert "after_merge" in premortem_score.ticket_signs(project, engine, T, NOW)


def test_after_merge_a_revert_after_7_days_or_of_another_pr_is_not_the_merges(project):
    engine = _merged_ticket(project)
    _base_repo(project, [("Add it (#5)", 10), ('Revert "Other (#50)"', 30), ('Revert "Add it (#5)"', 10 + 8 * 24)])
    assert "after_merge" not in premortem_score.ticket_signs(project, engine, T, NOW)


def test_after_merge_main_red_on_the_merge_commit(project):
    from mifal import base_red

    engine = _merged_ticket(project)
    shas = _base_repo(project, [("Add it (#5)", 10), ("Unrelated", 20)])
    assert "after_merge" not in premortem_score.ticket_signs(project, engine, T, NOW)
    base_red.store(engine, shas[1], ["tests/test_x.py::t"])
    assert "after_merge" not in premortem_score.ticket_signs(project, engine, T, NOW)  # red, but not on this PR's commit
    base_red.store(engine, shas[0], ["tests/test_x.py::t"])
    assert "after_merge" in premortem_score.ticket_signs(project, engine, T, NOW)


def test_after_merge_without_a_base_branch_reads_only_the_verify_run(project):
    engine = _merged_ticket(project)
    assert "after_merge" not in premortem_score.ticket_signs(project, engine, T, NOW)
