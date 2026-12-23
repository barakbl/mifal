"""One guard for every source of a flake (docs/flaky-tests.md, "One guard and the burst limit", #615).

A mass of tests that failed and then passed is an environment problem (open files, a full disk, load), not flakes. Every
path that records flakes calls `admit` first: when it trips nothing is recorded, one event is logged and the owner gets
one notice (`flaky_env_notice`, shown in the attention list), updated rather than repeated within an hour. The burst
limit holds fix tickets beyond `MAX_TICKETS_PER_HOUR` per hour and raises the same notice.

DB-only: state lives in the repo's settings table; the clock is a parameter so tests need no sleeps."""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import Engine

from . import flaky
from .settings import get_setting, set_setting

log = logging.getLogger("mifal.flaky")

# The burst log and the ticket counter are read-modify-writes of one setting each; callers run on several threads (#880).
_LOCK = threading.Lock()

NOTICE_KEY = "flaky_env_notice"  # {"id", "at", "text", "count"}
BURST_LOG_KEY = "flaky_burst_log"  # [{"at", "run", "id"}] of the local flakes of the last 30 minutes (#726)
LOCAL_SOURCES = ("base", "check", "repair", "main")
BURST_KEY = "flaky_ticket_burst"  # [iso time a fix ticket was opened, within the last hour]
NOTICE_WINDOW = timedelta(hours=1)  # a second trip within this updates the notice
NOTICE_SHOWN = timedelta(hours=6)
CHECK = "Check the machine (open files, disk, load)."
SOURCE_WORD = {"base": "base run", "retry": "CI retry", "rerun": "CI rerun", "check": "Tests step", "repair": "Repair step",
               "nightly": "nightly hunt", "main": "main rerun", "pr": "PR run",
               "stability": "stability job"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _when(raw: Any) -> datetime | None:
    try:
        return flaky._aware(datetime.fromisoformat(str(raw)))
    except ValueError:
        return None


def notice(engine: Engine, text: str, now: datetime | None = None, count: int = 0,
           on_change: Callable[[], None] | None = None, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """Raise the notice, or update the current one when it was raised less than an hour ago."""
    now = now or _now()
    cur = get_setting(engine, NOTICE_KEY)
    at = _when(cur.get("at")) if isinstance(cur, dict) else None
    if isinstance(cur, dict) and at is not None and now - at < NOTICE_WINDOW and cur.get("id"):
        rec = {"id": cur["id"], "at": cur["at"], "text": text, "count": int(cur.get("count") or 0) + 1}
    else:
        rec = {"id": now.strftime("%Y%m%d%H%M%S%f"), "at": now.isoformat(), "text": text, "count": 1}
    rec.update(extra or {})
    set_setting(engine, NOTICE_KEY, rec)
    if on_change is not None:
        try:
            on_change()
        except Exception:  # noqa: BLE001 - a push must not fail the run
            log.exception("could not push the flaky environment notice")
    return rec


def current_notice(engine: Engine, now: datetime | None = None) -> dict[str, Any] | None:
    now = now or _now()
    cur = get_setting(engine, NOTICE_KEY)
    if not isinstance(cur, dict) or not cur.get("id"):
        return None
    at = _when(cur.get("at"))
    return cur if at is not None and now - at < NOTICE_SHOWN else None


def _log_local(engine: Engine, run: str, ids: list[str], now: datetime) -> tuple[int, int]:
    """Log `ids` of `run` and return (distinct tests of this run, distinct tests of all local sources) in the last 30
    minutes, so a burst split across calls or steps adds up."""
    with _LOCK:
        raw = get_setting(engine, BURST_LOG_KEY, [])
        kept = [e for e in raw if isinstance(e, dict) and (w := _when(e.get("at"))) is not None
                and now - w < flaky.BURST_WINDOW] if isinstance(raw, list) else []
        kept += [{"at": now.isoformat(), "run": run, "id": i} for i in ids]
        set_setting(engine, BURST_LOG_KEY, kept)
    in_run = {e.get("id") for e in kept if run and e.get("run") == run}
    return len(in_run), len({e.get("id") for e in kept})


def admit(engine: Engine, source: str, head: str, ids: list[str], *, error: str | None = None,
          excerpts: dict[str, str] | None = None, retried: int | None = None, now: datetime | None = None, run: str = "",
          on_change: Callable[[], None] | None = None, event: Callable[[str, str], None] | None = None) -> list[str]:
    """The ids that may be recorded as flakes: all of them, or none when the run looks like an environment problem
    (more than `OVERLOAD_RETRIES` tests, a full-disk or timeout error, or mass failures with no failure text)."""
    if not ids:
        return ids
    n = retried if retried is not None else len(ids)
    empty = sum(1 for i in ids if not (excerpts or {}).get(i, "").strip()) if excerpts is not None else 0
    now = now or _now()
    reason = ""
    if source in LOCAL_SOURCES:  # the log counts even a call that trips: the next call of the burst trips too
        in_run, in_window = _log_local(engine, run, ids, now)
        if in_run > flaky.RUN_BURST:
            reason = f"{in_run} distinct tests from run {run} within 30 minutes"
        elif in_window > flaky.WINDOW_BURST:
            reason = f"{in_window} distinct tests from local runs within 30 minutes"
    if not (reason or flaky.overloaded(n, error) or empty > flaky.EMPTY_TEXT_SUSPECT):
        return ids
    first = (error or next((v for v in (excerpts or {}).values() if v.strip()), "") or "").strip().splitlines()
    first_error = first[0][:200] if first else "no failure text"
    word = SOURCE_WORD.get(source, source)
    message = (f"Ignored {n} flaky tests from a {word} on {head[:7]}: treated as an environment problem "
               f"({reason or 'first error: ' + first_error})")
    log.warning("flaky: %s", message)
    if event is not None:
        try:
            event("warning", message)
        except Exception:  # noqa: BLE001
            log.exception("could not log the flaky guard event")
    what = f"had {n} tests fail and then pass" + (f" ({reason})" if reason else "")
    notice(engine, f"A {word} on {head[:7]} {what}: treated as an environment problem, not flakes. {CHECK}", now, n,
           on_change)
    return []


def _recent_tickets(engine: Engine, now: datetime) -> list[str]:
    raw = get_setting(engine, BURST_KEY, [])
    return [t for t in raw if isinstance(t, str) and (w := _when(t)) is not None and now - w < timedelta(hours=1)] \
        if isinstance(raw, list) else []


def ticket_opened(engine: Engine, now: datetime | None = None) -> None:
    now = now or _now()
    with _LOCK:
        set_setting(engine, BURST_KEY, [*_recent_tickets(engine, now), now.isoformat()])


def claim_burst(engine: Engine, now: datetime | None = None) -> bool:
    """Take one of the hour's fix-ticket slots, check and count in one step. False when the limit is used up."""
    now = now or _now()
    with _LOCK:
        recent = _recent_tickets(engine, now)
        if len(recent) >= flaky.MAX_TICKETS_PER_HOUR:
            return False
        set_setting(engine, BURST_KEY, [*recent, now.isoformat()])
        return True


def ticket_released(engine: Engine, now: datetime | None = None) -> None:
    """Give back a slot taken by `claim_burst` (the ticket was not opened): drops the newest entry."""
    now = now or _now()
    with _LOCK:
        recent = _recent_tickets(engine, now)
        set_setting(engine, BURST_KEY, recent[:-1])


def burst_full(engine: Engine, now: datetime | None = None) -> bool:
    return len(_recent_tickets(engine, now or _now())) >= flaky.MAX_TICKETS_PER_HOUR


HELD_MARK = "Fix tickets held: "


def hold(engine: Engine, test_id: str, now: datetime | None = None, on_change: Callable[[], None] | None = None) -> None:
    """A fix ticket is held by the burst limit: raise the environment notice (the same one, updated). The text says how
    many fix tickets are held, and keeps an earlier mass-flake text of the same hour (#783)."""
    cur = current_notice(engine, now)
    held = [t for t in (cur.get("held") if cur else None) or [] if isinstance(t, str)]
    if test_id not in held:
        held.append(test_id)
    base = str(cur.get("text") or "").split(HELD_MARK)[0].strip() if cur else ""
    sentence = (f"{HELD_MARK}{len(held)} (the limit is {flaky.MAX_TICKETS_PER_HOUR} opened per hour; "
                f"e.g. `{held[0]}`).")
    text = f"{base} {sentence}" if base else f"{sentence} Treated as an environment problem, not flakes. {CHECK}"
    notice(engine, text, now, 1, on_change, extra={"held": held})
