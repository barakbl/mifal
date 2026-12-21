"""The five numbers that say how good the system is (#1214, docs/dashboard.md "Challenger numbers"): clean pass rate,
rework share, cost per merged ticket, brain weight, runs that needed help. Built from the stored scorecards (#1207), the
run rows and each step's `brain.json`; no model, no clock (the window comes from the query).

A merged ticket counts in the period its PR merged. Under `MIN_TICKETS` merged tickets a period is `not_enough_data`."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlmodel import Session, select

from . import brain, brain_index
from .challenges import TOGGLE
from .dashboard import DashQuery, _dt
from .db import ChallengeEffectRow, ChallengeRow, RunRow
from .hub import Hub, RepoContext
from .runtime import scorecard
from .runtime.paths import BRAIN_JSON, RuntimePaths
from .schemas import ChallengerGains, ChallengerOwn, ChallengerBrain, ChallengerNumbers, ChallengerPeriod, ChallengerPoint, ChallengerScope
from .settings import load_settings

__all__ = ["MIN_TICKETS", "TOGGLE", "build", "own"]

log = logging.getLogger("mifal.challenger_numbers")

MIN_TICKETS = 10
REASONED = ("failure", "paths")
_HELP_FIELDS = ("manager_actions", "inspector_notes", "owner_reruns")


@dataclass
class _Ticket:
    at: datetime  # when its PR merged
    clean: bool
    cost: float = 0.0  # every run of the ticket
    rework: float = 0.0
    total: float = 0.0


@dataclass
class _Run:
    at: datetime  # when it finished
    helped: bool
    brain_bytes: float | None
    injected: int = 0
    reasoned: int = 0


@dataclass
class _Scope:
    tickets: list[_Ticket] = field(default_factory=list)
    runs: list[_Run] = field(default_factory=list)
    notes: int | None = None


def _card(paths: RuntimePaths, ctx: RepoContext, ticket: str, seq: int) -> dict[str, Any] | None:
    try:
        row = scorecard.ensure(paths, ctx.engine, ticket, seq)
        data = json.loads(row.data_json) if row is not None else None
    except Exception:  # noqa: BLE001 - one broken run must not hide the numbers of the rest
        log.exception("no scorecard for %s/%s", ticket, seq)
        return None
    return data if isinstance(data, dict) else None


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _injected(paths: RuntimePaths, ticket: str, seq: int) -> tuple[int, int]:
    """(injected notes, those with a reason) over the steps of a run."""
    total = reasoned = 0
    root = paths.step_dir(ticket, seq, "x").parent
    for f in sorted(root.glob(f"*/{BRAIN_JSON}")) if root.is_dir() else []:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        ids = [n for n in data.get("injected") or [] if isinstance(n, str)]
        reasons = data.get("reasons") if isinstance(data.get("reasons"), dict) else {}
        total += len(ids)
        reasoned += sum(1 for n in ids if reasons.get(n) in REASONED)
    return total, reasoned


def _vault_notes(ctx: RepoContext) -> tuple[str, int]:
    path = brain.brain_dir(load_settings(ctx.project).brain_dir)
    return str(path), len(brain_index.note_files(brain.Vault(path))) if path.is_dir() else 0


def _gather(ctx: RepoContext, lo: datetime, hi: datetime) -> _Scope:
    """Merged tickets and finished runs of one repo in [lo, hi]."""
    paths = RuntimePaths(ctx.project)
    scope = _Scope()
    with Session(ctx.engine) as s:
        merged = [r for r in s.exec(select(RunRow).where(RunRow.pr_state == "merged", RunRow.kind != "explore")).all()
                  if (at := _dt(r.pr_merged_at)) is not None and lo <= at <= hi]
        tickets: dict[str, RunRow] = {}
        for r in merged:  # one count per ticket: its latest merging run
            if r.ticket not in tickets or r.seq > tickets[r.ticket].seq:
                tickets[r.ticket] = r
        for ticket, r in tickets.items():
            card = _card(paths, ctx, ticket, r.seq)
            t = _Ticket(at=_dt(r.pr_merged_at), clean=bool(card and card.get("clean_pass") is True))  # type: ignore[arg-type]
            for run in s.exec(select(RunRow).where(RunRow.ticket == ticket, RunRow.kind != "explore")).all():
                t.cost += run.cost_usd or 0.0
                rc = _card(paths, ctx, ticket, run.seq)
                rework = rc.get("rework") if rc else None
                if isinstance(rework, dict):
                    t.rework += _num(rework.get("cost_usd")) or 0.0
                    t.total += _num(rework.get("run_cost_usd")) or 0.0
            scope.tickets.append(t)
    for r in scorecard.finished_runs(ctx.engine, lo, hi):
        if r.kind == "explore":
            continue
        card = _card(paths, ctx, r.ticket, r.seq)
        if card is None:
            continue
        help_ = card.get("help") if isinstance(card.get("help"), dict) else {}
        helped = any(isinstance(help_.get(k), int) and help_[k] > 0 for k in _HELP_FIELDS)
        money = card.get("money") if isinstance(card.get("money"), dict) else {}
        total, reasoned = _injected(paths, r.ticket, r.seq)
        scope.runs.append(_Run(
            at=_dt(r.finished_at), helped=helped, brain_bytes=_num(money.get("brain_bytes_per_prompt")),  # type: ignore[arg-type]
            injected=total, reasoned=reasoned,
        ))
    return scope


def _period(scope: _Scope, notes: int | None, lo: datetime, hi: datetime) -> ChallengerPeriod:
    """The numbers of [lo, hi): `hi` is exclusive."""
    tickets = [t for t in scope.tickets if lo <= t.at < hi]
    runs = [r for r in scope.runs if lo <= r.at < hi]
    if len(tickets) < MIN_TICKETS:
        return ChallengerPeriod(state="not_enough_data", merged_tickets=len(tickets), runs=len(runs))
    total = sum(t.total for t in tickets)
    sizes = [r.brain_bytes for r in runs if r.brain_bytes is not None]
    injected = sum(r.injected for r in runs)
    return ChallengerPeriod(
        state="ok",
        merged_tickets=len(tickets),
        runs=len(runs),
        clean_pass_rate=round(sum(t.clean for t in tickets) / len(tickets), 4),
        rework_share=round(sum(t.rework for t in tickets) / total, 4) if total > 0 else 0.0,
        cost_per_ticket_usd=round(sum(t.cost for t in tickets) / len(tickets), 4),
        brain=ChallengerBrain(
            notes=notes,
            mean_bytes_per_prompt=round(sum(sizes) / len(sizes), 1) if sizes else None,
            reasoned_share=round(sum(r.reasoned for r in runs) / injected, 4) if injected else None,
        ),
        needed_help_share=round(sum(r.helped for r in runs) / len(runs), 4) if runs else None,
    )


def _bucket_start(at: datetime, q: DashQuery, bucket: str) -> datetime:
    local = at.astimezone(q.tz)
    day = local.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
    if bucket == "week":
        day -= timedelta(days=day.weekday())
    return day.replace(tzinfo=q.tz).astimezone(at.tzinfo)


def _bounds(q: DashQuery, bucket: str) -> list[tuple[datetime, datetime]]:
    """The buckets of [from, to], clipped to the window; the last one ends just after `to`."""
    end = q.to + timedelta(microseconds=1)
    out: list[tuple[datetime, datetime]] = []
    start = _bucket_start(q.from_, q, bucket)
    step = timedelta(days=7 if bucket == "week" else 1)
    while start < q.to:
        local = start.astimezone(q.tz).replace(tzinfo=None) + step
        nxt = local.replace(tzinfo=q.tz).astimezone(start.tzinfo)
        out.append((max(start, q.from_), end if nxt >= q.to else nxt))
        start = nxt
    return out


def build(hub: Hub, q: DashQuery, bucket: str = "week") -> ChallengerNumbers:
    window = q.to - q.from_
    prev_from = q.from_ - window
    end = q.to + timedelta(microseconds=1)
    contexts = [c for c in hub.contexts() if not q.repos or c.id in q.repos]
    gathered = [(c, _gather(c, prev_from, q.to)) for c in contexts]
    vaults: dict[str, int] = {}
    for ctx, scope in gathered:
        key, n = _vault_notes(ctx)
        vaults[key] = n
        scope.notes = n
    everyone = _Scope(
        tickets=[t for _, s in gathered for t in s.tickets], runs=[r for _, s in gathered for r in s.runs],
        notes=sum(vaults.values()) if vaults else None,
    )
    scopes = []
    for repo, scope in [("all", everyone), *((c.id, s) for c, s in gathered)]:
        scopes.append(ChallengerScope(
            repo=repo,
            current=_period(scope, scope.notes, q.from_, end),
            previous=_period(scope, scope.notes, prev_from, q.from_),
            series=[
                ChallengerPoint(start=lo.isoformat(), **_period(scope, scope.notes, lo, hi).model_dump())
                for lo, hi in _bounds(q, bucket)
            ],
        ))
    return ChallengerNumbers(
        **{"from": q.from_.isoformat()}, to=q.to.isoformat(), bucket=bucket,  # type: ignore[arg-type]
        min_tickets=MIN_TICKETS, scopes=scopes,
    )


def _usd_week(row: ChallengeRow) -> float:
    """A card's cost as dollars a week: only money units count ("$ a week", "$ a day", "$ a month"); others are 0."""
    unit = row.cost_unit.strip().lower()
    if row.cost_amount is None or not (unit.startswith("$") or unit.startswith("usd")):
        return 0.0
    if "day" in unit:
        return row.cost_amount * 7
    if "month" in unit:
        return row.cost_amount * 12 / 52
    return row.cost_amount


def own(hub: Hub, repos: list[str], days: int, now: datetime) -> ChallengerOwn:
    """The Challenger's own record over the selected repos (none = all): the counts of each repo's `challenge_effects.score`
    summed, the hit rate from the summed n and k, the age of the oldest card waiting for the owner, and the gains:
    measured (settled `worked`) and estimated (applied, not settled) kept apart, never one total."""
    from . import challenge_effects  # late: challenge_effects imports this module
    from .runtime.manager import ledger

    contexts = [c for c in hub.contexts() if not repos or c.id in repos]
    total = {k: 0 for k in ("opened", "proven", "not_proven", "accepted", "dismissed", "own_actions", "undone")}
    n = k = 0
    oldest: datetime | None = None
    measured = estimated = 0.0
    for ctx in contexts:
        one = challenge_effects.score(ctx.engine, days, now)
        for key in total:
            total[key] += one[key]
        n += one["hit_rate"]["n"]
        k += one["hit_rate"]["k"]
        with Session(ctx.engine) as s:
            effects = {e.challenge_id: e for e in s.exec(select(ChallengeEffectRow)).all()}
            for row in s.exec(select(ChallengeRow)).all():
                if row.state == "your_call" and (at := _dt(row.updated_at or row.created_at)) is not None:
                    oldest = at if oldest is None else min(oldest, at)
                effect = effects.get(row.id or 0)
                if row.state == "closed" and row.outcome == "worked" and effect is not None and effect.status == "worked":
                    measured += _usd_week(row)
                elif row.state == "applied" and (effect is None or effect.status == "pending"):
                    estimated += _usd_week(row)
    return ChallengerOwn(
        days=days, **total, hit_rate=ledger._rate(n, k),  # noqa: SLF001
        oldest_waiting_days=max(0, (now - oldest).days) if oldest is not None else None,
        gains=ChallengerGains(measured_usd_week=round(measured, 2), estimated_usd_week=round(estimated, 2)),
    )
