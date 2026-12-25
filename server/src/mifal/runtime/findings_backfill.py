"""One-time background job: fill the `findings` table from the run folders that exist (docs/phase2.md "Findings and
their outcomes"). No agent calls. It uses `finding_outcomes.record_run`, the function the engine uses live, so running
it again is safe. The repo `settings` row `findings_backfill` keeps `done`. Runs with an unreadable `run.json` or no
verdict files are skipped."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any

from ..schemas import RunRecord
from ..settings import get_setting, set_setting
from . import finding_outcomes, scorecard
from .paths import RuntimePaths

if TYPE_CHECKING:
    from .engine import Runtime

log = logging.getLogger("mifal.findings_backfill")

SETTING_KEY = "findings_backfill"
#: bump it when the outcome rules change: the job runs once more (v2: withdrawn, repeats, any coder change = fixed)
VERSION = 2


def is_done(rt: Runtime) -> bool:
    raw: Any = get_setting(rt.engine, SETTING_KEY, None)
    return isinstance(raw, dict) and bool(raw.get("done")) and raw.get("version") == VERSION


def backfill_all(rt: Runtime) -> tuple[int, int]:
    """Record every run folder. Returns (finding rows written, runs that failed)."""
    paths = RuntimePaths(rt.project)
    total = 0
    failed = 0
    for ticket in paths.list_tickets():
        for seq in paths.list_seqs(ticket):
            try:
                record = RunRecord.model_validate_json(paths.run_json(ticket, seq).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue  # no run.json or an unreadable one: skipped
            try:
                total += finding_outcomes.record_run(rt.engine, paths, record)
                if scorecard.stored(rt.engine, ticket, seq) is not None:  # a run without a card gets none here
                    scorecard.ensure(paths, rt.engine, ticket, seq)
            except Exception:  # noqa: BLE001  one broken run must not stop the rest
                failed += 1
                log.warning("findings backfill: run %s/%s failed", ticket, seq, exc_info=True)
    return total, failed


async def run_backfill(rt: Runtime) -> None:
    """Fill the table once, then mark the job done. When a run failed it is not marked: the next start retries."""
    if is_done(rt):
        return
    total, failed = await asyncio.to_thread(backfill_all, rt)
    if failed:
        log.warning("findings backfill: %d run(s) failed, not marked done; the next start retries", failed)
        return
    set_setting(rt.engine, SETTING_KEY, {"done": True, "version": VERSION, "findings": total})
    log.info("findings backfill done: %d findings", total)
