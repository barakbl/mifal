"""Causes, tickets and the watch (docs/manager.md, "Causes, tickets and the watch").

The detectors (`circles.py`, `standstill.py`, `check_times.py`) return signals. Here they become *causes*: tickets that
are stuck for the same reason are one cause, and one cause is one problem row, so one Inbox card and one message. A cause
that is mifal's or the repo's checks can be opened as a ticket (a draft written by code, opened by the owner's click); a
second case is added to the open ticket as a comment. After the ticket merges the manager watches for 14 days and says
whether the cause came back.

State is JSON under the settings key `manager_causes` (written under the merge manager's store lock). Nothing here calls a
model or stops or changes a ticket."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from ... import check_times as check_times_mod
from ... import merge_manager as mm
from ...db import IssueRow, ManagerEventRow, ManagerProblemRow, RunRow
from ...settings import get_setting, set_setting
from . import circles, detect, standstill, store
from .detect import Problem, cause_key
from .signals import CIRCLE, SLOW, STANDSTILL, Signal, when

if TYPE_CHECKING:
    from ..engine import Runtime

log = logging.getLogger("mifal.manager")

KEY = "manager_causes"
#: a cause not seen for this long is over: when it returns it is a new episode with a new card
SILENCE = timedelta(days=7)
#: after the fix merged, the manager watches this long
WATCH = timedelta(days=14)
#: a finished watch is kept this long (the next episode's number needs it), then dropped
KEEP_AFTER_WATCH = timedelta(days=90)
WATCH_KIND = store.WATCH_KIND
#: where the model may say a cause lies, and how the card names them
WHERE = {"ticket": "this ticket", "checks": "the repo's checks", "mifal": "mifal", "unknown": "unknown"}
CAUSE_ACTIONS = ("open_cause_ticket", "report_mifal")
#: what the model may offer on a cause card: nothing that stops or changes one of the tickets (the code adds the ticket for the cause)
CARD_ACTIONS = ("wait", "open_ticket", "change_setting")
MAX_EVIDENCE = 12


# ---- storage -------------------------------------------------------------------------------------


def load(engine: Engine) -> list[dict[str, Any]]:
    data = get_setting(engine, KEY, None)
    items = data.get("causes") if isinstance(data, dict) else None
    return [c for c in items if isinstance(c, dict) and c.get("key")] if isinstance(items, list) else []


def save(engine: Engine, causes: list[dict[str, Any]]) -> None:
    set_setting(engine, KEY, {"causes": causes})


def get(engine: Engine, key: str) -> dict[str, Any] | None:
    return next((c for c in load(engine) if c["key"] == key), None)


def _mutate(engine: Engine, key: str, **fields: Any) -> dict[str, Any] | None:
    """Set fields of one stored cause (read-modify-write under the store lock)."""
    with mm._store_lock:
        causes = load(engine)
        found = next((c for c in causes if c["key"] == key), None)
        if found is None:
            return None
        found.update(fields)
        save(engine, causes)
        return dict(found)


def is_cause_row(row: Any) -> bool:
    return bool(store.data_of(row).get("cause_card"))


def existing_sigs(engine: Engine) -> set[str]:
    """The signatures of the causes that have a card (a waiting ticket keeps those)."""
    return {s for c in load(engine) if not c.get("outcome") for s in c.get("sigs") or []}


# ---- words ---------------------------------------------------------------------------------------


def describe(sig: str) -> str:
    kind, _, rest = sig.partition(":")
    if kind == "job":
        return f"the CI job {rest} keeps failing"
    if kind == "test":
        return f"the test {rest} keeps failing"
    if kind == "timeout":
        return "CI runs out of time again and again" if rest == "ci" else f"the check {rest} runs out of time again and again"
    if kind == "review":
        ticket, _, node = rest.partition(":")
        return f"a reviewer ({node}) asks for the same fix again on #{ticket}"
    if kind == "empty":
        return f"a Coder round on #{rest} changed no code and another round followed"
    if kind == "standstill":
        return "nothing merges although tickets are running"
    if kind == "slow":
        return f"the CI job {rest} got much slower"
    return sig


def _tickets_text(tickets: list[int]) -> str:
    names = [f"#{t}" for t in tickets]
    if not names:
        return "No ticket"
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def kind_of(cause: dict[str, Any]) -> str:
    sigs = cause.get("sigs") or []
    if sigs and all(s.startswith("standstill:") for s in sigs):
        return STANDSTILL
    if sigs and all(s.startswith("slow:") for s in sigs):
        return SLOW
    return CIRCLE


def cost_of(cause: dict[str, Any]) -> tuple[int, int]:
    """(extra rounds, minutes of work) the cause cost: the rounds after the first one, over all cases."""
    cases = cause.get("cases") or []
    return sum(max(int(c.get("rounds") or 1) - 1, 0) for c in cases), sum(int(c.get("minutes") or 0) for c in cases)


def summary_of(cause: dict[str, Any]) -> str:
    sigs = cause.get("sigs") or []
    what = describe(sigs[0]) if sigs else "something is stuck"
    extra = f" (+{len(sigs) - 1} more)" if len(sigs) > 1 else ""
    kind = kind_of(cause)
    if kind == STANDSTILL:
        text = f"Nothing has merged for a long time although {_tickets_text(cause.get('tickets') or [])} are running"
    elif kind == SLOW:
        text = what[0].upper() + what[1:]
    else:
        text = f"{_tickets_text(cause.get('tickets') or [])} {'go' if len(cause.get('tickets') or []) != 1 else 'goes'} in circles: {what}{extra}"
    back = cause.get("came_back_of")
    if isinstance(back, dict):
        text = f"Came back {back.get('days', 0)} days after #{back.get('ticket')} merged: {text}"
    rounds, minutes = cost_of(cause)
    return text + (f" ({rounds} extra rounds, {minutes} min)" if rounds or minutes else "")


# ---- grouping ------------------------------------------------------------------------------------


def _same_slowdown(c: dict[str, Any], s: Signal) -> bool:
    """Jobs that got slow at the same commit are one cause."""
    since = s.extra.get("since")
    return s.kind == SLOW and bool(since) and any(case.get("since") == since for case in c.get("cases") or [])


def _live(c: dict[str, Any], now: datetime) -> bool:
    last = when(c.get("last_seen"))
    return not c.get("outcome") and not c.get("merged_at") and last is not None and now - last < SILENCE


def _case_of(s: Signal, *, also: bool = False) -> dict[str, Any]:
    return {
        "ticket": s.ticket, "sig": s.sig, "rounds": s.rounds, "minutes": s.minutes, "first_at": s.first_at,
        "started_at": s.started_at, "evidence": s.evidence[-4:], "also_hit": also, **({"since": s.extra["since"]} if s.extra.get("since") else {}),
    }


def _add_case(cause: dict[str, Any], s: Signal, *, also: bool = False) -> None:
    cases = cause.setdefault("cases", [])
    case = _case_of(s, also=also)
    for i, old in enumerate(cases):
        if old.get("ticket") == s.ticket and old.get("sig") == s.sig:
            case["also_hit"] = bool(old.get("also_hit")) and also
            cases[i] = case
            break
    else:
        cases.append(case)
    for t in [s.ticket, *s.extra.get("tickets", [])]:
        if isinstance(t, int) and t not in cause.setdefault("tickets", []):
            cause["tickets"].append(t)
    cause.setdefault("sigs", [])
    if s.sig not in cause["sigs"] and not also:
        cause["sigs"].append(s.sig)


def _new_cause(first: Signal, causes: list[dict[str, Any]], now: datetime) -> dict[str, Any]:
    episode = 1 + max((int(c.get("episode") or 1) for c in causes if first.sig in (c.get("sigs") or [])), default=0)
    return {
        "key": cause_key("cause", None, None, "", [first.sig, str(episode)]), "episode": episode, "sigs": [], "tickets": [],
        "cases": [], "first_seen": now.isoformat(), "last_seen": now.isoformat(), "ticket_no": None, "merged_at": None,
        "watch_until": None, "outcome": "", "posted": [], "origin": None, "came_back_of": None,
    }


def _fixed_for(causes: list[dict[str, Any]], sig: str) -> dict[str, Any] | None:
    """The newest cause with this signature whose fix merged and that is still watched."""
    mine = [c for c in causes if sig in (c.get("sigs") or []) and c.get("merged_at") and not c.get("outcome")]
    return max(mine, key=lambda c: str(c.get("merged_at")), default=None)


def update(engine: Engine, signals: list[Signal], now: datetime, running: set[int]) -> list[Problem]:
    """Group the signals into causes, store them and return one `Problem` per cause seen now."""
    with mm._store_lock:
        causes = load(engine)
        seen: list[dict[str, Any]] = []

        def touch(c: dict[str, Any]) -> dict[str, Any]:
            c["last_seen"] = now.isoformat()
            if c not in seen:
                seen.append(c)
            return c

        confirmed = [s for s in signals if not s.once]
        ordered = sorted(confirmed, key=lambda s: (s.kind == STANDSTILL, s.sig))
        for s in ordered:
            fixed = _fixed_for(causes, s.sig)
            if fixed is not None:
                merged = when(fixed.get("merged_at"))
                if merged is not None and (when(s.started_at) or now) <= merged:
                    continue  # a round that began before the fix merged ran without it
            target = next((c for c in causes if _live(c, now) and (s.sig in (c.get("sigs") or []) or _same_slowdown(c, s))), None)
            if target is None and s.kind == STANDSTILL:
                target = next((c for c in seen if kind_of(c) != STANDSTILL and set(c.get("tickets") or []) & running), None)
                target = target or next((c for c in causes if _live(c, now) and kind_of(c) != STANDSTILL
                                         and set(c.get("tickets") or []) & running), None)
            if target is None and s.kind == CIRCLE and s.ticket in running:
                target = next((c for c in causes if _live(c, now) and kind_of(c) == STANDSTILL), None)
            if target is None:
                target = _new_cause(s, causes, now)
                if fixed is not None:
                    fixed["outcome"] = "came_back"
                    merged = when(fixed.get("merged_at")) or now
                    target["came_back_of"] = {"ticket": fixed.get("ticket_no"), "days": max((now - merged).days, 0), "cause": fixed["key"]}
                causes.append(target)
            _add_case(target, s)
            touch(target)
        for s in signals:  # red once with the signature of a confirmed cause: also hit
            if not s.once:
                continue
            target = next((c for c in seen if s.sig in (c.get("sigs") or [])), None)
            if target is not None and s.ticket is not None and not any(
                    c.get("ticket") == s.ticket and c.get("sig") == s.sig for c in target.get("cases") or []):
                _add_case(target, s, also=True)
        horizon = now - KEEP_AFTER_WATCH
        kept = []
        for c in causes:
            end = when(c.get("watch_until")) or when(c.get("last_seen")) or now
            if end < horizon and c not in seen:
                continue
            kept.append(c)
        save(engine, kept)
    return [problem_of(c, running) for c in seen]


def problem_of(cause: dict[str, Any], running: set[int] | None = None) -> Problem:
    tickets = list(cause.get("tickets") or [])
    held = [t for t in tickets if running is None or t in running] or tickets
    rounds, minutes = cost_of(cause)
    evidence = [e for case in cause.get("cases") or [] for e in case.get("evidence") or []][:MAX_EVIDENCE]
    return Problem(
        key=cause["key"], kind=kind_of(cause), ticket=held[0] if held and kind_of(cause) == CIRCLE else None,
        summary=summary_of(cause),
        detail={
            "cause_card": True, "cause": cause["key"], "episode": cause.get("episode", 1), "tickets": tickets,
            "sigs": cause.get("sigs") or [], "rounds": rounds, "minutes": minutes, "evidence": evidence,
            "cases": [{k: v for k, v in c.items() if k != "evidence"} for c in cause.get("cases") or []],
            "came_back_of": cause.get("came_back_of"), "ticket_no": cause.get("ticket_no"),
        },
    )


# ---- the detectors -------------------------------------------------------------------------------


def circle_signals(ctx: detect.DetectCtx) -> list[Signal]:
    """The circles of every open ticket whose latest run has not delivered. A ticket that waits for a person gives no new
    signal; one that already has a card keeps it."""
    existing = existing_sigs(ctx.engine)
    gather = circles.gathering_jobs(ctx.project.root) if ctx.project is not None else set()
    out: list[Signal] = []
    for number, latest in detect._latest_runs(ctx.engine).items():  # noqa: SLF001
        if latest.status == "succeeded":
            continue
        with Session(ctx.engine) as s:
            rows = list(s.exec(select(RunRow).where(RunRow.ticket == latest.ticket, RunRow.kind != "verify").order_by(col(RunRow.seq))).all())
        records = []
        for row in rows:
            try:
                records.append(ctx.index.load(row.ticket, row.seq))
            except (OSError, ValueError):
                continue
        if not records:
            continue
        found = circles.ticket_signals(circles.TicketData(number, records, ctx.index.paths, gather))
        if latest.status == "waiting":
            found = [s for s in found if s.sig in existing]
        out.extend(found)
    return out


def standstill_signals(ctx: detect.DetectCtx) -> list[Signal]:
    return standstill.detect(ctx)


def slow_signals(ctx: detect.DetectCtx) -> list[Signal]:
    out: list[Signal] = []
    for job in check_times_mod.slow_jobs(ctx.engine, ctx.now):
        old, new = round(job.old_s / 60), round(job.new_s / 60)
        out.append(Signal(
            sig=f"slow:{job.job}", kind=SLOW, rounds=1, first_at=job.since_at, started_at=job.since_at,
            evidence=[f"{job.job} took {new} min on the newest commits; two weeks ago {old} min. It got slower from "
                      f"commit {job.since_sha[:7]} ({job.since_at[:16].replace('T', ' ')} UTC) on."],
            extra={"since": job.since_sha, "old_s": job.old_s, "new_s": job.new_s, "job": job.job},
        ))
    return out


DETECTORS = (
    ("circles", circle_signals, (CIRCLE,)),
    ("standstill", standstill_signals, (STANDSTILL,)),
    ("slow_check", slow_signals, (SLOW,)),
)


def collect(ctx: detect.DetectCtx, log_failure: Any = None) -> tuple[list[Signal], set[str]]:
    """The signals of the three detectors, and the problem kinds of a detector that broke (their rows stay as they are)."""
    signals: list[Signal] = []
    skipped: set[str] = set()
    for name, fn, kinds in DETECTORS:
        try:
            signals.extend(fn(ctx))
        except Exception as exc:  # noqa: BLE001 - one broken detector never stops the others
            log.exception("manager detector %s failed", name)
            skipped.update(kinds)
            if log_failure is not None:
                log_failure(name, exc)
    return signals, skipped


def running_tickets(ctx: detect.DetectCtx) -> set[int]:
    return {int(r.ticket) for r in ctx.index.active() if r.status == "running" and str(r.ticket).isdigit()}


# ---- the draft -----------------------------------------------------------------------------------


def _sha(engine: Engine) -> str:
    from ... import base_health

    try:
        snap = base_health.snapshot(engine)
    except Exception:  # noqa: BLE001 - the draft names the commit when it can
        snap = None
    return snap.sha[:7] if snap is not None and snap.sha else "main"


def draft(cause: dict[str, Any], sha: str = "main") -> tuple[str, str]:
    """The ticket for a cause, written by code: what happened, the cause (a guess is marked), the evidence, what it cost,
    and as the first criterion a test that fails with today's code. Redacted like the other texts that leave the machine."""
    from ..redact import default_redactor

    sigs = cause.get("sigs") or []
    title = f"Manager found: {describe(sigs[0]) if sigs else 'tickets are stuck'}"[:190]
    origin = cause.get("origin") or {}
    where = WHERE.get(str(origin.get("where")), "unknown")
    guess = "" if origin.get("sure") else " (a guess)"
    rounds, minutes = cost_of(cause)
    lines = ["## What happened", ""]
    for case in cause.get("cases") or []:
        who = f"#{case['ticket']}" if case.get("ticket") else "The whole line"
        also = " (also hit once)" if case.get("also_hit") else ""
        lines.append(f"- {who}: {describe(str(case.get('sig')))}, {case.get('rounds')} round(s), since {str(case.get('first_at') or '')[:16]}{also}.")
    lines += ["", "## Cause", "", f"Cause: {where}{guess}. {origin.get('text') or 'The manager has not found out more.'}", "", "## Evidence", ""]
    for e in list(origin.get("evidence") or [])[:6]:
        lines.append(f"- {e}")
    for case in cause.get("cases") or []:
        for e in (case.get("evidence") or [])[:3]:
            lines.append(f"- {e}")
    lines += [
        "", "## What it cost", "",
        f"{rounds} extra round(s) and {minutes} minutes of work across {len(cause.get('tickets') or [])} ticket(s).",
        "", "## Done when", "",
        f"- [ ] A test with the recorded case fails with today's code (`{sha}`) and passes with the fix.",
        "- [ ] The manager does not see this cause again for 14 days after the fix merged.",
    ]
    red = default_redactor()
    return red.text(title), red.text("\n".join(lines))


def drafted(engine: Engine, cause: dict[str, Any]) -> dict[str, Any]:
    title, body = draft(cause, _sha(engine))
    return {"title": title, "body": body}


def _shown(action: str, params: dict[str, Any]) -> str:
    """What the option's text on the card says: the full draft, because what is shown is what is opened."""
    sends = "Opens this ticket on this repo" if action == "open_cause_ticket" else "Sends this redacted issue to mifal's repo"
    return f"{sends}, only on your click:\n\n{params.get('title', '')}\n\n{params.get('body', '')}"


def refresh_draft(engine: Engine, cause: dict[str, Any]) -> bool:
    """The cases changed and no ticket is open: rewrite the draft in the stored decision, so what the card shows is what is
    opened. No model call. True when something was rewritten."""
    import json

    if cause.get("ticket_no"):
        return False
    row = store.get_problem(engine, cause["key"])
    if row is None or row.last_decision_id is None:
        return False
    shown = sorted((c.get("ticket"), c.get("sig")) for c in cause.get("cases") or [])
    if cause.get("shown") == [list(p) for p in shown]:
        return False
    with Session(engine) as s:
        event = s.get(ManagerEventRow, row.last_decision_id)
        if event is None:
            return False
        data = store.data_of(event)
        changed = False
        for option in data.get("options") or []:
            if isinstance(option, dict) and option.get("action") in CAUSE_ACTIONS:
                option["params"] = drafted(engine, cause)
                option["why"] = _shown(str(option["action"]), option["params"])
                changed = True
        if changed:
            event.data_json = json.dumps(data, default=str)
            s.add(event)
            s.commit()
    if changed:
        _mutate(engine, cause["key"], shown=[list(p) for p in shown])
    return changed


# ---- the card's decision -------------------------------------------------------------------------


def unknown_decision(cause: dict[str, Any], why: str) -> dict[str, Any]:
    """The card made by code when the search did not run (budget used up, or two invalid answers): the cause is unknown,
    and the search runs again in the same card once there is budget."""
    evidence = [e for case in cause.get("cases") or [] for e in case.get("evidence") or []][:4]
    text = f"Cause: unknown ({why}). {summary_of(cause)}. " + " ".join(evidence)
    return {
        "analysis": text[:1500],
        "options": [{"action": "wait", "params": {"minutes": 60, "for": "the cause to be searched"}, "label": "Leave it for now",
                     "why": "The search for the cause runs again as soon as the manager has budget."}],
        "recommended": 0, "confidence": 0.3, "escalate": False,
        "origin": {"where": "unknown", "text": "", "evidence": [], "sure": False},
        "search_pending": True, "model": "none", "valid": True, "cost_usd": 0.0,
        "tokens": {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0},
    }


def finish_decision(rt: Runtime, row: ManagerProblemRow, data: dict[str, Any]) -> dict[str, Any]:
    """The model's decision for a cause card, finished by code: the origin without evidence becomes `unknown`, the analysis
    starts with the cause line, `same_as` merges two causes, and the ticket draft is the first option when the cause is
    mifal's or the repo's checks."""
    from ...settings import load_manager
    from . import track

    cause = get(rt.engine, row.key)
    if cause is None:
        return data
    origin = dict(data.get("origin") or {})
    where = str(origin.get("where") or "unknown")
    evidence = [str(e) for e in origin.get("evidence") or [] if str(e).strip()]
    if where not in WHERE or (where in ("mifal", "checks") and not evidence):
        where = "unknown"
    sure = bool(origin.get("sure")) and where != "unknown"
    origin = {"where": where, "text": str(origin.get("text") or "")[:600], "evidence": evidence[:6], "sure": sure}
    out = dict(data)
    out["origin"] = origin
    note = ""
    same = str(data.get("same_as") or "")
    if same and same != row.key:
        merged = merge(rt.engine, row.key, same)
        if merged:
            note = f" The manager judged this to be the same cause as one it knew before ({merged})."
            cause = get(rt.engine, row.key) or cause
    cause = _mutate(rt.engine, row.key, origin=origin) or cause
    out["analysis"] = f"Cause: {WHERE[where]}{'' if sure else ' (a guess)'}. {data.get('analysis', '')}{note}"[:1500]
    given = [o for o in data.get("options") or [] if isinstance(o, dict)]
    recommended = int(data.get("recommended") or 0)
    pick = given[recommended] if 0 <= recommended < len(given) else None
    options = [o for o in given if o.get("action") in CARD_ACTIONS]
    if not options:
        options = [{"action": "wait", "params": {"minutes": 60, "for": "a look at the cause"}, "label": "Leave it for now",
                    "why": "Nothing here stops or changes a ticket for you."}]
    offer: dict[str, Any] | None = None
    if where in ("mifal", "checks"):
        if where == "mifal" and not track.is_mifal_repo(rt.project):
            if load_manager(rt.project).report_misses:
                offer = {"action": "report_mifal", "label": "Report to mifal"}
        else:
            offer = {"action": "open_cause_ticket", "label": "Open a ticket for the cause"}
    index = next((i for i, o in enumerate(options) if o is pick), 0)
    if offer is not None:
        offer["params"] = drafted(rt.engine, cause)
        offer["why"] = _shown(offer["action"], offer["params"])
        options.insert(0, offer)
        index += 1
        _mutate(rt.engine, row.key, shown=sorted([[c.get("ticket"), c.get("sig")] for c in cause.get("cases") or []]))
    out["options"] = options[:5]
    out["recommended"] = min(index, max(len(out["options"]) - 1, 0))
    return out


def merge(engine: Engine, keep: str, drop: str) -> str:
    """The model said `keep` and `drop` are one cause: `drop` joins `keep`, its card resolves. Returns what the dropped
    cause was about, for the card, or "" when `drop` is not a stored cause."""
    with mm._store_lock:
        causes = load(engine)
        a = next((c for c in causes if c["key"] == keep), None)
        b = next((c for c in causes if c["key"] == drop), None)
        if a is None or b is None:
            return ""
        for s in b.get("sigs") or []:
            if s not in a["sigs"]:
                a["sigs"].append(s)
        for t in b.get("tickets") or []:
            if t not in a["tickets"]:
                a["tickets"].append(t)
        a["cases"] = [*a.get("cases", []), *[c for c in b.get("cases") or [] if (c.get("ticket"), c.get("sig")) not in
                                              {(x.get("ticket"), x.get("sig")) for x in a.get("cases", [])}]]
        if b.get("ticket_no") and not a.get("ticket_no"):
            for field in ("ticket_no", "merged_at", "watch_until", "posted"):
                a[field] = b.get(field)
        if b.get("merged_at"):  # the fixed cause came back: the watch ends with "came back"
            merged = when(b["merged_at"]) or datetime.now(timezone.utc)
            a["came_back_of"] = {"ticket": b.get("ticket_no"), "days": max((datetime.now(timezone.utc) - merged).days, 0), "cause": drop}
            b["outcome"] = "came_back"
            a["ticket_no"], a["merged_at"], a["watch_until"] = None, None, None
        else:
            causes.remove(b)
        save(engine, causes)
    store.set_state(engine, drop, "resolved")
    return describe((b.get("sigs") or [drop])[0])


# ---- the ticket and the second case --------------------------------------------------------------


def set_ticket(engine: Engine, key: str, number: int | None) -> None:
    """The owner opened (or undid) the ticket for this cause. The cases it holds are in it: only later ones are commented."""
    cause = get(engine, key)
    if cause is None:
        return
    posted = sorted({c.get("ticket") for c in cause.get("cases") or [] if c.get("ticket")} | set(cause.get("tickets") or [])) if number else []
    _mutate(engine, key, ticket_no=number, posted=posted, merged_at=None, watch_until=None)


def case_comment(cause: dict[str, Any], ticket: int) -> str:
    mine = [c for c in cause.get("cases") or [] if c.get("ticket") == ticket]
    lines = [f"Another case of this cause: #{ticket}."]
    for c in mine:
        lines.append(f"- {describe(str(c.get('sig')))}: {c.get('rounds')} round(s), {c.get('minutes')} min after the first.")
        lines += [f"  - {e}" for e in (c.get("evidence") or [])[:2]]
    from ..redact import default_redactor

    return default_redactor().text("\n".join(lines))


async def post_cases(rt: Runtime, key: str) -> int:
    """One comment on the open ticket for each held-up ticket that is not in it yet. A case counts as posted only after
    GitHub accepted the comment; a failed one is tried again on the next pass. From the async side, never the sweep thread."""
    import asyncio

    from ..ports import GitHubError

    cause = get(rt.engine, key)
    github = rt.ports.github
    if cause is None or not cause.get("ticket_no") or github is None or cause.get("merged_at"):
        return 0
    done = 0
    for ticket in list(cause.get("tickets") or []):
        if ticket in (cause.get("posted") or []):
            continue
        try:
            await asyncio.to_thread(github.create_comment, int(cause["ticket_no"]), case_comment(cause, ticket))
        except GitHubError as exc:
            log.warning("manager: could not add the case of #%s to #%s: %s", ticket, cause["ticket_no"], exc)
            break
        latest = get(rt.engine, key) or cause
        _mutate(rt.engine, key, posted=[*(latest.get("posted") or []), ticket])
        store.add_event(rt.engine, "action", f"Added the case of #{ticket} to #{cause['ticket_no']}", at=rt.manager_clock(),
                        problem_key=key, ticket=ticket, data={"auto": False, "case_added": ticket, "issue": cause["ticket_no"]})
        done += 1
    return done


# ---- the watch -----------------------------------------------------------------------------------


def _merged_at(engine: Engine, ticket: int) -> datetime | None:
    with Session(engine) as s:
        rows = s.exec(select(RunRow).where(RunRow.ticket == str(ticket), RunRow.pr_state == "merged")).all()
    times = [t for r in rows if (t := when(r.pr_merged_at)) is not None]
    return min(times) if times else None


def _issue_closed(engine: Engine, ticket: int) -> bool:
    with Session(engine) as s:
        issue = s.get(IssueRow, ticket)
    return issue is not None and issue.state == "closed"


def watch(engine: Engine, now: datetime) -> list[str]:
    """Follow the tickets opened for causes. A merge starts the 14 days; a ticket closed without a merge is forgotten, so the
    cause can raise a card again; 14 days without the cause coming back is said once in the Inbox. Returns the events' texts.
    ("Came back" is `update`: a round that started after the merge gives a new episode.)"""
    said: list[str] = []
    with mm._store_lock:
        causes = load(engine)
        for c in causes:
            number = c.get("ticket_no")
            if not number or c.get("outcome"):
                continue
            if not c.get("merged_at"):
                merged = _merged_at(engine, number)
                if merged is not None:
                    c["merged_at"], c["watch_until"] = merged.isoformat(), (merged + WATCH).isoformat()
                    said.append(f"#{number} merged: the manager watches for 14 days whether the cause comes back.")
                elif _issue_closed(engine, number):
                    c["ticket_no"], c["posted"] = None, []
                    said.append(f"#{number} was closed without a merge: the cause can raise a card again.")
                continue
            until = when(c.get("watch_until"))
            if until is not None and now >= until:
                c["outcome"] = "gone"
                said.append(f"The cause of #{number} did not come back in 14 days.")
                _watch_item(engine, c, now, said[-1])
        save(engine, causes)
    for text in said:
        store.add_event(engine, "watch", text, at=now, data={"cause_watch": True})
    return said


def _watch_item(engine: Engine, cause: dict[str, Any], now: datetime, text: str) -> None:
    """The text-only Inbox item for a finished watch (made like the digest: the owner dismisses it)."""
    key = f"{WATCH_KIND}:{cause['key']}"
    event_id = store.add_event(engine, "digest", text, at=now, problem_key=key, data={"cause_watch": cause["key"]})
    with Session(engine) as s:
        s.merge(ManagerProblemRow(
            key=key, kind=WATCH_KIND, first_seen=store.stamp(now), last_seen=store.stamp(now), state="waiting_owner",
            last_decision_id=event_id, summary=text,
        ))
        s.commit()
