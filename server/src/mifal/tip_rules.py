"""The rules the owner accepted from a post-mortem (issue #1309): kept per repo (at most 10), added to the Planner's
instructions for the tip, and recorded on each run (`tip_rule_ids`) so that the next post-mortem can compare the share
of right tips before and after a rule."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy.engine import Engine

from .schemas import TipRule, TipRuleEffect, TipVerdictRow
from .tip_verdict import _load, _lock, _save

RULES_KEY = "tip_rules"
MAX_RULES = 10
MIN_RULE_RUNS = 5  # runs on each side of a rule before it is judged
TEXT_MAX = 400


class RulesFull(Exception):
    """The repo already has 10 accepted rules."""


def load(engine: Engine) -> list[TipRule]:
    out: list[TipRule] = []
    for raw in _load(engine, RULES_KEY, []):
        try:
            out.append(TipRule.model_validate(raw))
        except ValueError:
            continue
    return out


def add_unlocked(engine: Engine, text: str, pattern: str = "", postmortem: str | None = None) -> TipRule:
    """`add` for a caller that holds `tip_verdict._lock` already."""
    text = " ".join(text.split())[:TEXT_MAX]
    if not text:
        raise ValueError("a rule needs text")
    rules = load(engine)
    if len(rules) >= MAX_RULES:
        raise RulesFull
    rule = TipRule(id=uuid.uuid4().hex[:8], text=text, pattern=" ".join(pattern.split())[:TEXT_MAX],
                   accepted_at=datetime.now(timezone.utc).isoformat(), postmortem=postmortem)
    _save(engine, RULES_KEY, [r.model_dump() for r in [*rules, rule]])
    return rule


def add(engine: Engine, text: str, pattern: str = "", postmortem: str | None = None) -> TipRule:
    with _lock:
        return add_unlocked(engine, text, pattern, postmortem)


def remove(engine: Engine, rule_id: str) -> bool:
    with _lock:
        rules = load(engine)
        kept = [r for r in rules if r.id != rule_id]
        if len(kept) == len(rules):
            return False
        _save(engine, RULES_KEY, [r.model_dump() for r in kept])
    return True


def _share(rows: list[TipVerdictRow]) -> float | None:
    judged = [r for r in rows if r.verdict != "cant_tell"]
    return round(sum(r.verdict == "right" for r in judged) / len(judged), 4) if judged else None


def effect(rule: TipRule, rows: list[TipVerdictRow]) -> TipRuleEffect:
    """The share of right tips (of the runs with a verdict) before the rule against the runs whose Planner had it.
    Before: runs without the rule that started before it was accepted."""
    after = [r for r in rows if rule.id in r.rule_ids and r.verdict != "cant_tell"]
    before = [r for r in rows if rule.id not in r.rule_ids and r.verdict != "cant_tell"
              and (r.started_at or "") < rule.accepted_at]
    out = TipRuleEffect(rule_id=rule.id, before_runs=len(before), after_runs=len(after),
                        before_share=_share(before), after_share=_share(after))
    if len(before) >= MIN_RULE_RUNS and len(after) >= MIN_RULE_RUNS:
        out.status = "helped" if (out.after_share or 0.0) > (out.before_share or 0.0) else "did_not_help"
    return out
