"""The flake budget (docs/flaky-tests.md, "Flake budget"): how flaky the suite is right now, as two numbers the board shows.

- the share of the pushes to the base branch in the last 7 days whose CI run held a retried test (it passed only on the
  in-job retry), and
- the number of active flaky tests (a flake in the last 7 days, not quarantined, not fixed).

A banner shows above 2% or above 5 tests. The pushes are recorded by `base_health.record_test_times`, from the report it
already reads once per commit. DB only: no GitHub here."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.engine import Engine

from . import flaky
from . import merge_manager as mm

STATE_KEY = "flake_budget"  # {"pushes": {sha: {"at": iso, "retried": bool}}}
WINDOW = timedelta(days=7)
KEEP = 300  # pushes kept (a repo that merges a push a minute would still hold 5 hours)
MAX_SHARE = 0.02  # banner above this share of pushes
MAX_ACTIVE = 5  # banner above this many active flaky tests


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _load(engine: Engine) -> dict[str, Any]:
    raw = mm.get_setting(engine, STATE_KEY, {})
    pushes = raw.get("pushes") if isinstance(raw, dict) else None
    return {"pushes": dict(pushes) if isinstance(pushes, dict) else {}}


def record_push(engine: Engine, sha: str, retried: bool, now: datetime | None = None) -> bool:
    """Count the CI run of the base-branch commit `sha` once: `retried` when a test failed and then passed in it.
    False when the commit is already counted."""
    now = now or _now()
    with mm._store_lock:
        data = _load(engine)
        if sha in data["pushes"]:
            return False
        data["pushes"][sha] = {"at": now.isoformat(), "retried": bool(retried)}
        while len(data["pushes"]) > KEEP:  # insertion order: drop the oldest
            del data["pushes"][next(iter(data["pushes"]))]
        mm.set_setting(engine, STATE_KEY, data)
    return True


def counted(engine: Engine, sha: str) -> bool:
    return sha in _load(engine)["pushes"]


def compute(engine: Engine, now: datetime | None = None) -> dict[str, Any]:
    """`{pushes, retried, share, active, banner, max_share, max_active, over_share, over_active}` for the board; `share` is 0..1 and 0 without a push in the window."""
    now = now or _now()
    pushes = retried = 0
    for p in _load(engine)["pushes"].values():
        try:
            at = flaky._aware(datetime.fromisoformat(str(p.get("at"))))
        except ValueError:
            continue
        if now - at <= WINDOW:
            pushes += 1
            retried += 1 if p.get("retried") else 0
    active = sum(1 for r in flaky.list_all(engine) if r.state == "active" and flaky._recent(r, now) >= 1)
    share = retried / pushes if pushes else 0.0
    over_share, over_active = share > MAX_SHARE, active > MAX_ACTIVE
    return {"pushes": pushes, "retried": retried, "share": round(share, 4), "active": active,
            "banner": over_share or over_active, "max_share": MAX_SHARE, "max_active": MAX_ACTIVE,
            "over_share": over_share, "over_active": over_active}
