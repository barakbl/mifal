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
        assert fb.backfill_all(h.rt) == 2  # forced again: same rows, no duplicates
        assert [r.id for r in rows(h)] == ids

    asyncio.run(main())
