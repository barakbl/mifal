"""Post-run retro: one cheap agent call that proposes reusable learnings (docs/repo-knowledge.md §9).

OWNER: S3. S1 calls `schedule(executor)` right after `_finish` (issue/feedback runs that succeeded or failed).
Contract stub.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..schemas import RetroOutput, RunRecord
from .brief import Brief

if TYPE_CHECKING:  # pragma: no cover
    from .executor import RunExecutor

RETRO_DIR = "retro"  # runs/<seq>/retro/
MAX_LEARNINGS = 5


def wants_retro(record: RunRecord, learn_from_runs: bool) -> bool:
    """issue/feedback run, status succeeded|failed, learn_from_runs."""
    raise NotImplementedError


def build_retro_brief(record: RunRecord, run_dir: Path, existing_titles: list[str]) -> Brief:
    raise NotImplementedError


def parse_retro(structured: dict[str, Any] | None) -> RetroOutput | None:
    raise NotImplementedError


def schedule(executor: RunExecutor) -> None:
    """Start the retro in a background task tied to the runtime (not the run task). Sets `record.retro` to running,
    then succeeded/failed/skipped, adds the cost to the run, saves, creates knowledge items, `bus.knowledge()`."""
    raise NotImplementedError
