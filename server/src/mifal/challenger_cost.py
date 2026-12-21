"""The cost estimate of a Challenger card (#1289, docs/challenger.md "Cost estimate"): a short line under "The risk", kept when
the owner clicks the main button and set beside the real cost when the linked ticket merges. Code only, no model call.

It is an estimate for a typical piece of work, not for this one. It is not the cost chip (what the problem costs today) and not
"What it costs" of #1288 (the downside in words): the labels keep them apart and the numbers are never added."""

from __future__ import annotations

import json
import statistics
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from .db import ChallengeRow, RunRow

WINDOW_DAYS = 30
MIN_TICKETS = 10  # fewer finished tickets than this and nothing is estimated
MIN_CARDS = 5  # the Budget line needs this many cards with both numbers
OPEN_STATES = ("new", "testing", "your_call")
FREE_ACTIONS = ("retire_note", "filler_on", "filler_off")
NOT_ENOUGH = "Not enough finished tickets here to estimate."
REWRITE_UNRECORDED = NOT_ENOUGH  # #1289: no per-rewrite cost is recorded yet, so the ticket's own fallback text
FREE = "Free."
SETTING = "Free to change. It may change what later runs cost."
_DONE_KINDS = ("issue", "feedback")


def round_usd(x: float) -> float:
    """Whole dollars from $2, else to 10 cents."""
    return float(round(x)) if x >= 2 else round(x, 1)


def money(x: float) -> str:
    r = round_usd(x)
    return f"${r:.0f}" if r >= 2 else f"${r:.2f}"


def _when(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        at = datetime.fromisoformat(text)
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def ticket_estimate(engine: Engine, now: datetime) -> dict[str, Any] | None:
    """The typical cost of a ticket in this repo: for each ticket with a succeeded run in the last 30 days, the sum of all its
    runs; the median and the middle half. None below 10 such tickets."""
    since = now - timedelta(days=WINDOW_DAYS)
    with Session(engine) as s:
        rows = list(s.exec(select(RunRow.ticket, RunRow.status, RunRow.kind, RunRow.cost_usd, RunRow.finished_at)).all())
    totals: dict[str, float] = {}
    done: set[str] = set()
    for ticket, status, kind, cost, finished in rows:
        if not str(ticket).isdigit():
            continue  # brain-*, explore: not a ticket
        totals[ticket] = totals.get(ticket, 0.0) + float(cost or 0.0)
        at = _when(finished)
        if status == "succeeded" and kind in _DONE_KINDS and at is not None and at >= since:
            done.add(ticket)
    costs = sorted(totals[t] for t in done)
    if len(costs) < MIN_TICKETS:
        return None
    q = statistics.quantiles(costs, n=4, method="inclusive")
    return {"median": statistics.median(costs), "low": q[0], "high": q[2], "n": len(costs)}


def rewrite_estimate(engine: Engine, now: datetime) -> dict[str, Any] | None:
    """The median cost of a librarian rewrite here. The librarian books its cost under `brain-<repo>` as a whole, with no record
    per rewrite, so there is nothing to take a median of: None (the card says it cannot estimate). Never a made-up number."""
    return None


class Estimates:
    """The estimates of one request, each computed once however many cards ask."""

    def __init__(self, engine: Engine, now: datetime) -> None:
        self.engine, self.now = engine, now
        self._ticket: tuple[dict[str, Any] | None] | None = None
        self._rewrite: tuple[dict[str, Any] | None] | None = None

    def ticket(self) -> dict[str, Any] | None:
        if self._ticket is None:
            self._ticket = (ticket_estimate(self.engine, self.now),)
        return self._ticket[0]

    def rewrite(self) -> dict[str, Any] | None:
        if self._rewrite is None:
            self._rewrite = (rewrite_estimate(self.engine, self.now),)
        return self._rewrite[0]

    def for_card(self, row: ChallengeRow) -> dict[str, Any] | None:
        """The number the main button of this card would store, or None (free, a card about you, or not enough data)."""
        if row.target == "owner":
            return None
        if row.proposal_kind == "ticket_draft":
            return self.ticket()
        if row.proposal_kind == "own_action" and row.action == "queue_rewrite":
            return self.rewrite()
        return None


def text_for(row: ChallengeRow, est: Estimates) -> str | None:
    """The line of an open card with a proposal, by what the main button does; None when the card has none."""
    if row.state not in OPEN_STATES or row.target == "owner":
        return None
    kind = row.proposal_kind
    if kind == "ticket_draft":
        e = est.ticket()
        if e is None:
            return NOT_ENOUGH
        lo, hi = money(e["low"]), money(e["high"])
        usually = f", usually {lo} to {hi}" if lo != hi else ""
        return f"About {money(e['median'])}{usually}. Based on {e['n']} finished tickets in this repo."
    if kind == "own_action":
        if row.action in FREE_ACTIONS:
            return FREE
        if row.action == "queue_rewrite":
            e = est.rewrite()
            if e is None:
                return REWRITE_UNRECORDED
            return f"About {money(e['median'])}, when the librarian rewrites it."
        return None
    if kind == "setting_change":
        return SETTING
    return None


def stored_of(row: ChallengeRow) -> dict[str, Any] | None:
    try:
        data = json.loads(row.estimate_json or "{}")
    except ValueError:
        return None
    return data if isinstance(data, dict) and "median" in data else None


def stamp(estimate: dict[str, Any] | None, now: datetime) -> str:
    """What is stored with the card on the click: median, range, number of tickets, date. `{}` when nothing was estimated."""
    if estimate is None:
        return "{}"
    return json.dumps({k: float(estimate[k]) if k != "n" else int(estimate[k]) for k in ("median", "low", "high", "n")}
                      | {"at": now.isoformat()})


def summary_of(stored: dict[str, Any] | None, real: float | None) -> str | None:
    if stored is None:
        return None
    text = f"Estimated about {money(stored['median'])}"
    if money(stored["low"]) != money(stored["high"]):
        text += f" ({money(stored['low'])} to {money(stored['high'])})"
    if real is None:
        return text + "."
    return f"{text}, it cost ${real:.2f}."


def view(row: ChallengeRow, est: Estimates) -> dict[str, Any]:
    """The `cost_estimate` object of a card in the API: the line of an open card, what was stored and the real cost."""
    stored = stored_of(row)
    real = row.real_cost_usd
    return {
        "text": text_for(row, est),
        "stored": stored,
        "real_usd": real,
        "summary": summary_of(stored, real) if row.state not in OPEN_STATES else None,
    }


def real_cost(engine: Engine, ticket: int) -> float:
    """The cost of all the runs of a ticket."""
    with Session(engine) as s:
        return round(sum(float(c or 0.0) for c in s.exec(select(RunRow.cost_usd).where(RunRow.ticket == str(ticket))).all()), 6)


def budget_line(engine: Engine) -> dict[str, Any] | None:
    """Beside the weekly meter: how good the estimates were, once at least 5 cards have both numbers."""
    with Session(engine) as s:
        rows = list(s.exec(select(ChallengeRow).where(col(ChallengeRow.real_cost_usd).is_not(None))).all())
    pairs = []
    for r in rows:
        st = stored_of(r)
        if st is not None:
            pairs.append((st, float(r.real_cost_usd or 0.0)))
    if len(pairs) < MIN_CARDS:
        return None
    inside = sum(1 for st, real in pairs if st["low"] <= real <= st["high"])
    ratios = [real / st["median"] for st, real in pairs if st["median"] > 0]
    ratio = statistics.median(ratios) if ratios else None
    text = f"Cost estimates: {inside} of {len(pairs)} were inside the range."
    if ratio is not None:
        text += f" Real costs were {ratio:.1f} times the estimate."
    return {"cards": len(pairs), "inside_range": inside, "median_ratio": round(ratio, 3) if ratio is not None else None, "text": text}
