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
from . import finding_outcomes
from .paths import RuntimePaths

if TYPE_CHECKING:
    from .engine import Runtime

log = logging.getLogger("mifal.findings_backfill")

SETTING_KEY = "findings_backfill"


def is_done(rt: Runtime) -> bool:
    raw: Any = get_setting(rt.engine, SETTING_KEY, None)
    return isinstance(raw, dict) and bool(raw.get("done"))


def backfill_all(rt: Runtime) -> int:
    """Record every run folder. Returns the number of finding rows written."""
    paths = RuntimePaths(rt.project)
    total = 0
    for ticket in paths.list_tickets():
        for seq in paths.list_seqs(ticket):
            try:
                record = RunRecord.model_validate_json(paths.run_json(ticket, seq).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue  # no run.json or an unreadable one: skipped
            total += finding_outcomes.record_run(rt.engine, paths, record)
    return total


async def run_backfill(rt: Runtime) -> None:
    """Fill the table once, then mark the job done. A failure is logged by the caller; the next start retries."""
    if is_done(rt):
        return
    total = await asyncio.to_thread(backfill_all, rt)
    set_setting(rt.engine, SETTING_KEY, {"done": True, "findings": total})
    log.info("findings backfill done: %d findings", total)
