"""One manager pass: detect, record, resolve what is gone, log. No agent, no action (docs/manager.md)."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import TYPE_CHECKING

from ... import premortem_score
from ...settings import load_manager
from .. import progress
from . import causes, detect, facts, ledger, store, track

if TYPE_CHECKING:
    from ..engine import Runtime

log = logging.getLogger("mifal.manager")


def _causes(rt: Runtime, ctx: detect.DetectCtx, now: datetime, skipped: set[str]) -> list[detect.Problem]:
    """The causes behind circles, a standstill and slow checks (`causes.py`): one problem per cause. A broken detector
    leaves its kinds as they were; so does a failure to store the causes."""
    try:
        causes.watch(rt.engine, now)  # a merged fix starts its 14 days before a new signal is read against it
    except Exception:  # noqa: BLE001 - the next pass tries again
        log.exception("manager could not follow the tickets opened for causes")

    def failed(name: str, exc: Exception) -> None:
        try:
            store.add_event(rt.engine, "error", f"Detector {name} failed: {exc}", at=now, data={"detector": name})
        except Exception:  # noqa: BLE001
            log.exception("manager could not log the failure of detector %s", name)

    signals, broken = causes.collect(ctx, failed)
    skipped.update(broken)
    try:
        return causes.update(rt.engine, signals, now, causes.running_tickets(ctx))
    except Exception as exc:  # noqa: BLE001
        log.exception("manager could not group the causes")
        skipped.update(kind for _, _, kinds in causes.DETECTORS for kind in kinds)
        failed("causes", exc)
        return []


def _refresh_drafts(rt: Runtime, rows: list[detect.Problem]) -> None:
    """A cause got another case: the draft in its card is rewritten (no model call), so what is shown is what is opened."""
    for p in rows:
        try:
            cause = causes.get(rt.engine, p.key)
            if cause is not None:
                causes.refresh_draft(rt.engine, cause)
        except Exception:  # noqa: BLE001
            log.exception("manager could not rewrite the draft of %s", p.key)


def sweep_once(rt: Runtime) -> list[detect.Problem] | None:
    """None when the manager is off for this repo (nothing is read or written). Otherwise the problems found.

    A detector that raises is logged and written to the activity log; the others still run and the problems of the
    broken one are left as they were (not resolved)."""
    manager = load_manager(rt.project)
    if not manager.enabled:
        return None
    now = rt.manager_clock()
    try:
        ledger.backfill(rt.engine, rt.project, now)  # once per repo (a marker)
    except Exception:  # noqa: BLE001 - the next pass tries again
        log.exception("manager could not backfill the suggestion ledger")
    ctx = detect.DetectCtx(
        repo_id=rt.repo_key, project=rt.project, engine=rt.engine, index=rt.index, now=now, free_slots=rt.slots.free(),
        attention=rt.manager_attention, stuck_factor=manager.stuck_factor,
        wait_of=lambda record, step: facts.safe_wait(rt, record, step, now),
        progress_of=lambda record, step: progress.snapshot(rt.project.root, record.ticket, record.seq, step.id),
        runaways=getattr(getattr(rt, "leftover_watcher", None), "flagged", None),
        usage_limited=rt.usage_limit.active(),
    )
    found: list[detect.Problem] = []
    skipped: set[str] = set()
    for name, fn, kinds in detect.DETECTORS:
        if name == "attention" and rt.manager_attention is None:
            skipped.update(kinds)  # no list to read (a standalone runtime): leave those problems alone
            continue
        try:
            found.extend(fn(ctx))
        except Exception as exc:  # noqa: BLE001 - one broken detector never stops the others or the loop
            log.exception("manager detector %s failed", name)
            skipped.update(kinds)
            try:
                store.add_event(rt.engine, "error", f"Detector {name} failed: {exc}", at=now, data={"detector": name})
            except Exception:  # noqa: BLE001
                log.exception("manager could not log the failure of detector %s", name)
    cause_rows = _causes(rt, ctx, now, skipped)
    found.extend(cause_rows)
    seen: set[str] = set()
    for p in found:
        if p.key in seen:
            continue
        seen.add(p.key)
        store.upsert_problem(rt.engine, p, now)
    store.resolve_gone(rt.engine, seen, now, skipped)
    _refresh_drafts(rt, cause_rows)
    try:
        ledger.sweep(rt.engine, now, rt.project)
    except Exception:  # noqa: BLE001
        log.exception("manager could not settle or prune its ledger")
    track.raise_offers(rt, now)  # the demotion offers and harness reviews (never raises)
    try:
        premortem_score.settle_pending(rt.project, rt.engine, now)  # Premortem risks that waited for a merge's 7 days (#1051)
    except Exception:  # noqa: BLE001
        log.exception("could not settle the premortem scores")
    try:
        store.prune(rt.engine, now)
    except Exception:  # noqa: BLE001 - a failed prune must not fail the sweep; the next pass tries again
        log.exception("manager could not prune its old rows")
    return found
