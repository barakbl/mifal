"""The one-time backfill of the `findings` table from the run folders (#251)."""

from __future__ import annotations

import asyncio
import json

from engine_stubs import Harness
from sqlmodel import Session, select

from mifal.db import FindingRow
from mifal.runtime import findings_backfill as fb
from mifal.runtime.paths import VERDICT_JSON
from mifal.runtime.runindex import save_record
from mifal.schemas import RunRecord, StepRecord
from mifal.settings import get_setting


def seed_run(h: Harness, ticket: str, with_verdict: bool = True) -> None:
    step = StepRecord(id="01-code-review", index=1, node_id="n1", node_type="agent", node_name="Code review",
                      role="reviewer", status="succeeded")  # type: ignore[arg-type]
    rec = RunRecord(ticket=ticket, seq=1, kind="issue", status="succeeded", steps=[step],  # type: ignore[arg-type]
                    created_at="2026-12-01T00:00:00+00:00")
    save_record(h.paths, rec)
    if with_verdict:
        d = h.paths.step_dir(ticket, 1, step.id)
        d.mkdir(parents=True, exist_ok=True)
        (d / VERDICT_JSON).write_text(json.dumps({"verdict": "request_changes", "summary": "s", "findings": [
            {"severity": "should_fix", "summary": f"item of {ticket}", "file": "a.py", "line": 1}]}))


def rows(h: Harness) -> list[FindingRow]:
    with Session(h.engine) as s:
        return list(s.exec(select(FindingRow).order_by(FindingRow.id)).all())


def test_backfill_fills_the_table_once_and_can_repeat(tmp_path):
    async def main():
        h = Harness(tmp_path)
        seed_run(h, "11")
        seed_run(h, "12")
        seed_run(h, "13", with_verdict=False)  # an old run with no verdict file: skipped without an error
        h.paths.run_dir("14", 1).mkdir(parents=True)
        h.paths.run_json("14", 1).write_text("{not json")  # an unreadable run.json
        assert not fb.is_done(h.rt)
        await fb.run_backfill(h.rt)
        got = rows(h)
        assert sorted(r.summary for r in got) == ["item of 11", "item of 12"]
        assert all(r.outcome == "open_at_delivery" for r in got)
        assert fb.is_done(h.rt) and get_setting(h.engine, fb.SETTING_KEY)["findings"] == 2
        ids = [r.id for r in got]
        await fb.run_backfill(h.rt)  # done: nothing runs
        assert [r.id for r in rows(h)] == ids
        assert fb.backfill_all(h.rt) == (2, 0)  # forced again: same rows, no duplicates
        assert [r.id for r in rows(h)] == ids

    asyncio.run(main())


def test_an_old_done_setting_recounts_once_and_rebuilds_cards_without_challenger_cards(tmp_path):
    from mifal.db import ChallengeCaseRow, ScorecardRow
    from mifal.runtime import scorecard
    from mifal.settings import set_setting

    async def main():
        h = Harness(tmp_path)
        seed_run(h, "21")
        set_setting(h.engine, fb.SETTING_KEY, {"done": True, "findings": 0})  # the first version of the job
        assert not fb.is_done(h.rt)
        row = scorecard.ensure(h.paths, h.engine, "21", 1)
        assert row is not None
        with Session(h.engine) as s:  # make it a stale version-1 card
            r = s.exec(select(ScorecardRow)).one()
            r.version, r.data_json = 1, "{}"
            s.add(r)
            s.commit()
        await fb.run_backfill(h.rt)
        assert fb.is_done(h.rt)
        card = scorecard.stored(h.engine, "21", 1)
        assert card.version == scorecard.VERSION and card.data_json != "{}"
        with Session(h.engine) as s:
            assert s.exec(select(ChallengeCaseRow)).all() == []
        before = (card.data_json, [(r.id, r.outcome, r.outcome_at) for r in rows(h)])
        fb.backfill_all(h.rt)  # forced again: nothing changes
        again = scorecard.stored(h.engine, "21", 1)
        assert (again.data_json, [(r.id, r.outcome, r.outcome_at) for r in rows(h)]) == before

    asyncio.run(main())


def test_a_failed_run_keeps_the_recount_open_for_the_next_start(tmp_path, monkeypatch):
    from mifal.runtime import finding_outcomes

    async def main():
        h = Harness(tmp_path)
        seed_run(h, "31")
        seed_run(h, "32")
        real = finding_outcomes.record_run

        def flaky(engine, paths, record):
            if record.ticket == "31":
                raise RuntimeError("database is locked")
            return real(engine, paths, record)

        monkeypatch.setattr(finding_outcomes, "record_run", flaky)
        await fb.run_backfill(h.rt)
        assert not fb.is_done(h.rt)  # the next start retries
        assert [r.summary for r in rows(h)] == ["item of 32"]  # the other run was still recorded
        monkeypatch.setattr(finding_outcomes, "record_run", real)
        await fb.run_backfill(h.rt)
        assert fb.is_done(h.rt)

    asyncio.run(main())
