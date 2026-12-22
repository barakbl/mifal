"""A verdict on each Planner Coder tip (issue #1309, docs/dashboard.md "Model tips"), by rule and with no model.

| Verdict   | When |
| Too low   | the tip was easy, and the Coder needed 3 or more rounds, or the run failed because of its code |
| Too high  | the tip was hard, the Coder ran on medium, and one round was enough |
| Right     | the tip was easy and the Coder needed 1 or 2 rounds; or the tip was hard, ran on medium, and needed 2 or more |
| Can't tell| the tip was hard and the Coder ran on high, the owner changed the model or effort, or the run was cancelled |

A round is a finished Coder step. Only rounds caused by the code count (a failed check, or a review that asked for
changes); a round for a known flaky test, an environment problem, a usage limit, a merge conflict or the owner's own new
wish does not. The owner may correct a verdict (kept in the repo's settings rows); the correction wins."""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.engine import Engine
from sqlmodel import Session

from . import dashboard_effort
from .db import SettingRow
from .runtime.coder_tip import family
from .runtime.paths import RuntimePaths
from .runtime.states import is_succeeded_or_failed
from .schemas import TipCorrection, TipRound, TipVerdictRow

log = logging.getLogger("mifal.tip_verdict")

CORRECTIONS_KEY = "tip_verdict_corrections"
VERDICTS = ("too_low", "too_high", "right", "cant_tell")
LABELS = {"too_low": "Too low", "too_high": "Too high", "right": "Right", "cant_tell": "Can't tell"}
#: the causes of a round that do not count, with the sentence that says so
_NOT_COUNTED = {
    "flaky": "a known flaky test",
    "environment": "an environment problem",
    "limit": "a usage or turn limit",
    "conflict": "a merge conflict",
    "sendback": "the owner's own new wish",
}
_lock = threading.Lock()


# ------------------------------------------------------------------ the owner's corrections


def _load(engine: Engine, key: str, default: Any) -> Any:
    with Session(engine) as s:
        row = s.get(SettingRow, key)
    if row is None:
        return default
    try:
        data = json.loads(row.value_json)
    except ValueError:
        return default
    return data if isinstance(data, type(default)) else default


def _save(engine: Engine, key: str, value: Any) -> None:
    with Session(engine) as s:
        s.merge(SettingRow(key=key, value_json=json.dumps(value)))
        s.commit()


def corrections(engine: Engine) -> dict[str, TipCorrection]:
    out: dict[str, TipCorrection] = {}
    for ref, raw in _load(engine, CORRECTIONS_KEY, {}).items():
        try:
            out[ref] = TipCorrection.model_validate(raw)
        except ValueError:
            log.warning("tip verdict correction %s is unreadable; ignored", ref)
    return out


def set_correction(engine: Engine, ref: str, verdict: str, note: str) -> TipCorrection:
    corr = TipCorrection(verdict=verdict, note=" ".join(note.split())[:300], at=datetime.now(timezone.utc).isoformat())  # type: ignore[arg-type]
    with _lock:
        data = _load(engine, CORRECTIONS_KEY, {})
        data[ref] = corr.model_dump()
        _save(engine, CORRECTIONS_KEY, data)
    return corr


def take_back(engine: Engine, ref: str) -> bool:
    with _lock:
        data = _load(engine, CORRECTIONS_KEY, {})
        if ref not in data:
            return False
        del data[ref]
        _save(engine, CORRECTIONS_KEY, data)
    return True


# ------------------------------------------------------------------ rounds and the verdict


def _cause(steps: list[dict]) -> tuple[str, str, bool]:
    """(kind, text, counts) of the steps between two Coder rounds: the first one that counts, else the first that does not."""
    skipped: tuple[str, str, bool] | None = None
    for s in steps:
        name = str(s.get("node_name") or s.get("id") or "step")
        err = s.get("error") if isinstance(s.get("error"), dict) else {}
        reason = str(err.get("reason") or "")
        if s.get("status") == "usage_limited" or reason.startswith("limit:") or "usage_limit" in reason:
            kind = "limit"
        elif s.get("node_type") == "check" and s.get("status") == "failed":
            if s.get("flaky_known"):
                kind = "flaky"
            elif s.get("failure_category") == "environment":
                kind = "environment"
            else:
                return "check", f"{name}: the {s.get('check_kind') or 'check'} check failed", True
        elif s.get("role") == "reviewer" and s.get("verdict") == "request_changes":
            title = " ".join(str(s.get("summary") or "").split())[:160]
            return "review", f"{name} asked for changes" + (f": {title}" if title else ""), True
        else:
            continue
        if skipped is None:
            skipped = (kind, f"{name}: {_NOT_COUNTED[kind]}", False)
    if skipped is not None:
        return skipped
    return "unknown", "no failed check or review is recorded before it", True


def rounds_of(data: dict) -> list[TipRound]:
    steps = sorted((s for s in data.get("steps") or [] if isinstance(s, dict)), key=lambda s: s.get("index") or 0)
    coder = [s for s in steps if s.get("role") == "coder" and is_succeeded_or_failed(s.get("status"))]
    fb = data.get("feedback") if isinstance(data.get("feedback"), dict) else {}
    out: list[TipRound] = []
    for i, c in enumerate(coder):
        if i == 0:
            kind = fb.get("kind")
            if kind in ("conflict", "sendback"):
                out.append(TipRound(n=1, kind=kind, text=f"the first round: {_NOT_COUNTED[kind]}", counts=False))
            else:
                out.append(TipRound(n=1, kind="base", text="the first round"))
            continue
        between = [s for s in steps if (coder[i - 1].get("index") or 0) < (s.get("index") or 0) < (c.get("index") or 0)
                   and s.get("role") != "coder"]
        kind, text, counts = _cause(between)
        out.append(TipRound(n=i + 1, kind=kind, text=text, counts=counts))
    return out


def _code_failure(data: dict) -> bool:
    """The run failed and nothing says it was not the code's fault."""
    if data.get("status") != "failed":
        return False
    err = data.get("error") if isinstance(data.get("error"), dict) else {}
    reason = str(err.get("reason") or "")
    if reason.startswith("limit:") or "usage_limit" in reason or "environment" in reason:
        return False
    fb = data.get("feedback") if isinstance(data.get("feedback"), dict) else {}
    if fb.get("kind") == "conflict":
        return False
    for s in data.get("steps") or []:
        if isinstance(s, dict) and s.get("status") == "failed" and (
            s.get("flaky_known") or s.get("failure_category") in ("environment", "preexisting")
        ):
            return False
    return True


def decide(*, hard: bool, ran_high: bool, changed: bool, cancelled: bool, counted: int, code_failed: bool) -> tuple[str, str]:
    """(verdict, reason) by the table."""
    if cancelled:
        return "cant_tell", "The run was cancelled, so it says nothing about the tip."
    if changed:
        return "cant_tell", "The owner changed the model or effort, so the tip did not decide what ran."
    if hard:
        if ran_high:
            return "cant_tell", "The tip was hard and the Coder ran on high: nobody knows how medium would have done."
        if counted <= 1 and not code_failed:
            return "too_high", "The tip was hard, the Coder ran on medium, and one round was enough."
        if counted <= 1:
            return "right", "The tip was hard, the Coder ran on medium, and the run failed because of its code."
        return "right", f"The tip was hard, the Coder ran on medium and needed {counted} rounds."
    if counted >= 3:
        return "too_low", f"The tip was easy, but the Coder needed {counted} rounds."
    if code_failed:
        return "too_low", "The tip was easy, but the run failed because of its code."
    return "right", f"The tip was easy and the Coder needed {counted} round{'s' if counted != 1 else ''}."


def _fmt(model: object, effort: object) -> str:
    return " · ".join(p for p in (family(model if isinstance(model, str) else None), effort if isinstance(effort, str) else None) if p)


def row_of(data: dict, ticket: str, seq: int, fixes: dict[str, TipCorrection] | None = None) -> TipVerdictRow | None:
    """The row of one run.json; None for a run without a tip or one that has not finished."""
    run = dashboard_effort.parse_run(data)
    if run is None:
        return None
    tip = data["coder_tip"]
    rounds = rounds_of(data)
    counted = max(1, sum(r.counts for r in rounds)) if rounds else 1
    coder = [s for s in data.get("steps") or [] if isinstance(s, dict) and s.get("role") == "coder"]
    last = max(coder, key=lambda s: (s.get("index") or 0), default=None)
    ran = _fmt(last.get("model") or last.get("model_started"), last.get("effort")) if last else ""
    verdict, reason = decide(
        hard=dashboard_effort._is_hard_tip(tip),  # noqa: SLF001
        ran_high=run.group == "hard_high", changed=run.group is None or bool(data.get("model_changes")),
        cancelled=data.get("status") == "cancelled", counted=counted, code_failed=_code_failure(data),
    )
    ref = f"{ticket}/{seq}"
    fix = (fixes or {}).get(ref)
    issue = data.get("issue") if isinstance(data.get("issue"), dict) else {}
    return TipVerdictRow(
        ref=ref, ticket=ticket, seq=seq, title=issue.get("title") or data.get("ticket_title"),
        started_at=data.get("started_at") or data.get("created_at"), tip=_fmt(tip.get("model"), tip.get("effort")),
        why=str(tip.get("why") or ""), hard=dashboard_effort._is_hard_tip(tip), ran=ran or None,  # noqa: SLF001
        status=str(data.get("status") or ""), rounds=rounds, counted_rounds=counted, rule_verdict=verdict,  # type: ignore[arg-type]
        reason=reason, correction=fix, verdict=fix.verdict if fix else verdict,  # type: ignore[arg-type]
        rule_ids=[str(i) for i in data.get("tip_rule_ids") or []],
    )


def rows_for(items: list[tuple[RuntimePaths, str, int]], fixes: dict[str, TipCorrection]) -> list[TipVerdictRow]:
    out: list[TipVerdictRow] = []
    for paths, ticket, seq in items:
        path: Path = paths.run_json(ticket, seq)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        row = row_of(data, ticket, seq, fixes)
        if row is not None:
            out.append(row)
    out.sort(key=lambda r: (r.started_at or "", r.ticket, r.seq), reverse=True)
    return out


def counts(rows: list[TipVerdictRow]) -> dict[str, int]:
    return {v: sum(r.verdict == v for r in rows) for v in VERDICTS}
