"""The third occurrence of one environment problem in 14 days opens one Backlog ticket (#244)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from sqlmodel import Session, select
from test_phase6_runtime import harness, steps

from mifal import env_problems
from mifal.db import EnvOccurrence, EnvProblemTicket

NOFIX = {"match": {"role": "repairer"}, "structured": {
    "diagnosis_md": "The virtualenv of the worktree is missing its test dependencies; nothing here can fix it. " * 2,
    "cause": "environment", "fix": "none"}}
FLAKE = {"match": {"role": "repairer"}, "structured": {**NOFIX["structured"], "verdict": "flake"}}
MARK = "<!-- mifal:env-problem:"


def run(coro):
    return asyncio.run(coro)


async def _one_run(h):
    n = h.issue()
    await h.run_to_idle()
    return n


def _fix_tickets(h):
    return [i for i in h.gh.list_open_issues() if i.title.startswith("Fix the cause: ")]


def _all_fix_tickets(h):
    return [i for i in h.gh.state.issues if i.title.startswith("Fix the cause: ")]


def test_the_third_occurrence_opens_one_backlog_ticket_and_a_fourth_comments(tmp_path):
    async def main():
        h = harness(tmp_path, {"run-tests.sh": ["env"]}, responses=[NOFIX])
        await h.rt.start()
        for _ in range(2):
            await _one_run(h)
        assert _all_fix_tickets(h) == []
        third = await _one_run(h)
        tickets = _all_fix_tickets(h)
        assert len(tickets) == 1
        t = tickets[0]
        assert t.labels == ["bug"] and MARK in t.body and t.body.count("- **") == 3
        assert "mifal:needs-input" in h.gh.labels_of(third)
        assert not any(label.startswith("mifal:") for label in t.labels)  # Backlog: no workflow label, no run
        review = steps(h.record(third), "Environment problem")[0].review.diagnosis_md
        assert f"Seen 3 times in 14 days · fix ticket #{t.number}" in review
        assert any(f"Opened #{t.number}" in e.get("message", "") for e in h.events(third))
        assert h.gh.comment_bodies(t.number) == []

        await _one_run(h)  # a fourth: one comment, not a second ticket
        assert len(_all_fix_tickets(h)) == 1
        assert len(h.gh.comment_bodies(t.number)) == 1
        await _one_run(h)  # a fifth the same day: no second comment
        assert len(h.gh.comment_bodies(t.number)) == 1
        await h.rt.stop()

    run(main())


def test_the_repair_brief_shows_the_count_and_the_ticket(tmp_path):
    async def main():
        h = harness(tmp_path, {"run-tests.sh": ["env"]}, responses=[NOFIX])
        await h.rt.start()
        for _ in range(3):
            await _one_run(h)
        number = _all_fix_tickets(h)[0].number
        await _one_run(h)
        rec = h.record(h.gh.state.issues[-1].number)
        prompt = (h.paths.step_dir(str(rec.ticket), rec.seq, steps(rec, "Repair Run tests")[0].id) / "prompt.md").read_text()
        assert f"Seen 3 times in 14 days · fix ticket #{number}" in prompt
        await h.rt.stop()

    run(main())


def test_occurrences_older_than_14_days_do_not_count(tmp_path):
    async def main():
        h = harness(tmp_path, {"run-tests.sh": ["env"]}, responses=[NOFIX])
        await h.rt.start()
        for _ in range(2):
            await _one_run(h)
        old = datetime.now(timezone.utc) - timedelta(days=15)
        with Session(h.engine) as s:
            for o in s.exec(select(EnvOccurrence)).all():
                o.at = old
                s.add(o)
            s.commit()
        await _one_run(h)
        assert _all_fix_tickets(h) == []
        await h.rt.stop()

    run(main())


def test_after_the_ticket_is_closed_three_new_occurrences_open_a_new_one(tmp_path):
    async def main():
        h = harness(tmp_path, {"run-tests.sh": ["env"]}, responses=[NOFIX])
        await h.rt.start()
        for _ in range(3):
            await _one_run(h)
        first = _all_fix_tickets(h)[0].number
        h.gh.close_issue(first)
        for _ in range(2):
            await _one_run(h)
        assert len(_all_fix_tickets(h)) == 1  # the occurrence that saw the close counts as the first
        await _one_run(h)
        tickets = _all_fix_tickets(h)
        assert len(tickets) == 2 and tickets[1].number != first and tickets[1].state == "open"
        await h.rt.stop()

    run(main())


def test_a_flake_verdict_is_not_counted(tmp_path):
    async def main():
        h = harness(tmp_path, {"run-tests.sh": ["env"]}, responses=[FLAKE])
        await h.rt.start()
        for _ in range(3):
            await _one_run(h)
        with Session(h.engine) as s:
            assert s.exec(select(EnvOccurrence)).all() == []
        assert _all_fix_tickets(h) == []
        await h.rt.stop()

    run(main())


def test_a_failing_ticket_does_not_fail_the_run(tmp_path, monkeypatch):
    async def main():
        h = harness(tmp_path, {"run-tests.sh": ["env"]}, responses=[NOFIX])
        await h.rt.start()
        monkeypatch.setattr(h.gh, "create_issue", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
        for _ in range(3):
            n = await _one_run(h)
        assert h.record(n).status == "waiting" and steps(h.record(n), "Environment problem")
        with Session(h.engine) as s:
            assert s.exec(select(EnvProblemTicket)).all() == []
        await h.rt.stop()

    run(main())


def test_the_ticket_body_names_its_sections_and_explains_the_target():
    occ = env_problems.EnvOccurrence(signature="s", target="setup", cause="environment", line="boom", sample="boom\n  at x",
                                     ticket=1, run_seq=1, step_id="02-setup")
    body = env_problems.ticket_body("s", [occ])
    assert "## Error text (latest occurrence)" in body and "First error line" not in body
    assert "the kind of check that failed" in body
