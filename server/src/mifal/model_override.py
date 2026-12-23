"""A ticket's Coder model and effort (issue #832, docs/workflows.md).

Precedence, for the model and the effort separately: the ticket's override > the workflow node > the agent file > the
repo default. It applies to the Coder and all its fix rounds, from the next Coder step on (a running step has already
resolved its model). Changes wait in a pending list (a repo setting) until the next Coder step starts: the executor
moves them into `run.json` (`model_changes`) with that step as `first_step`, so the API never writes a live record."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from .models import MOVABLE, current_id, family_of, price_ratio
from .agents import AgentMeta, load_agent_meta
from .config import Project
from .db import IssueRow, RunRow
from .runtime.coder_tip import family
from .runtime.paths import RuntimePaths
from .runtime.roles import resolve_effort, resolve_role
from .schemas import (
    AgentNode, CoderTip, ModelChange, ModelEffort, ModelEstimate, PlannerBoostRecord, RuntimeSettings, TipEffortRecord,
    TipModelRecord,
)
from .settings import get_setting, load_settings, set_setting
from .util import iso

log = logging.getLogger(__name__)

#: the family the owner picks -> the model id the Coder runs with
FAMILY_IDS: dict[str, str] = {f: current_id(f) for f in MOVABLE}
#: the price ratio between the families from the list of models (Opus costs 2x Sonnet per token); the estimate's fallback
PRICE_RATIO: dict[str, float] = price_ratio()
MIN_SAMPLES = 5  # fewer samples of a combination: the estimate falls back to the price ratio
WINDOW = 30  # the average is of the last 30 Coder steps of a combination
PENDING_PREFIX = "model_change_pending:"
EFFORTS: tuple[str, ...] = ("low", "medium", "high", "xhigh", "max")


def model_id(fam: str | None) -> str | None:
    return FAMILY_IDS.get(fam) if fam else None


def get_ticket(engine: Engine, number: int) -> tuple[str | None, str | None]:
    """The ticket's own (model family, effort); (None, None) = Default for both."""
    with Session(engine) as s:
        row = s.get(IssueRow, number)
    if row is None:
        return None, None
    fam = row.model_override if row.model_override in FAMILY_IDS else None
    return fam, row.effort_override if row.effort_override in EFFORTS else None


def set_ticket(engine: Engine, number: int, fam: str | None, effort: str | None) -> bool:
    """False when the issue is not in the cache."""
    with Session(engine) as s:
        row = s.get(IssueRow, number)
        if row is None:
            return False
        row.model_override, row.effort_override = fam, effort
        s.add(row)
        s.commit()
    return True


#: the efforts that count as "high or more" (issue #1308)
HIGH_EFFORTS: tuple[str, ...] = ("high", "xhigh", "max")


def is_hard(tip: CoderTip | None) -> bool:
    """A ticket is hard when the Planner's tip says `opus`, or an effort of high, xhigh or max."""
    return tip is not None and (tip.model == "opus" or tip.effort in HIGH_EFFORTS)


def decide_tip_effort(
    tip: CoderTip | None, mode: str, number: int, configured: str | None, override_effort: str | None = None,
    own_setting: bool = False,
) -> tuple[str | None, TipEffortRecord | None]:
    """Issue #1308: the Coder's effort and the record of why, in this one place. `configured` is the effort the node,
    the agent file or the repo default gives (None: none of them). Off: `configured`, no record. On or compare: the tip
    only raises a hard ticket to `high` (compare: even ticket numbers; odd ones stay), never lowers, never beats the
    ticket's own setting, and a Coder with no effort anywhere starts with `medium` explicitly. The record's group follows
    the effort that runs (issue #1326): a hard ticket is `high` (high, xhigh, max), `medium` or `low` (left out).
    `own_setting`: the ticket has its own model or effort."""
    if mode not in ("on", "compare"):
        return override_effort or configured, None
    hard = is_hard(tip)
    base = configured or "medium"
    wants_high = mode == "on" or number % 2 == 0
    if override_effort:
        effort, reason = override_effort, "the ticket's own setting wins"
    elif tip is None:
        effort, reason = base, "no tip: unchanged"
    elif not hard:
        effort, reason = base, "easy tip: unchanged"
    elif not wants_high:
        effort, reason = base, f"compare: stays on {base}"
    elif base in HIGH_EFFORTS:
        effort, reason = base, f"already at {base}"
    else:
        effort, reason = "high", "raised to high by the tip"
    group = "easy" if not hard else "high" if effort in HIGH_EFFORTS else "medium" if effort == "medium" else "low"
    return effort, TipEffortRecord(
        mode=mode, hard=hard, group=group, from_=base, to=effort, reason=reason,  # type: ignore[arg-type]
        own_setting=own_setting or bool(override_effort),
    )


def is_hard_for_model(tip: CoderTip | None) -> bool:
    """The Planner's tip says `opus` (issue #1350). The effort alone never moves the model."""
    return tip is not None and tip.model == "opus"


def decide_tip_model(
    tip: CoderTip | None, mode: str, number: int, configured: str, override_model: str | None = None,
    own_setting: bool = False,
) -> tuple[str, TipModelRecord | None]:
    """Issue #1350: the Coder's model id and the record of why, in this one place. `configured` is the model id the node,
    the agent file or the repo default gives. Off: `configured`, no record. On or compare: a ticket whose tip says Opus
    runs on Opus (compare: even ticket numbers; odd ones stay, so a retry, a fix round and a restart keep their group).
    It only raises (a Coder already on Opus stays there, whatever the tip) and never beats the ticket's own choice. The
    record's group follows the model that runs: `opus`, `sonnet` (a hard ticket that stayed) or `easy`."""
    if mode not in ("on", "compare"):
        return override_model or configured, None
    hard = is_hard_for_model(tip)
    wants_opus = mode == "on" or number % 2 == 0
    if override_model:
        model, reason = override_model, "the ticket's own setting wins"
    elif tip is None:
        model, reason = configured, "no tip: unchanged"
    elif not hard:
        model, reason = configured, "easy tip: unchanged"
    elif family(configured) == "opus":
        model, reason = configured, "already on opus"
    elif not wants_opus:
        model, reason = configured, "compare: stays on sonnet"
    else:
        model, reason = FAMILY_IDS["opus"], "raised to opus by the tip"
    group = "easy" if not hard else "opus" if family(model) == "opus" else "sonnet"
    return model, TipModelRecord(
        mode=mode, hard=hard, group=group, from_=configured, to=model, reason=reason,  # type: ignore[arg-type]
        own_setting=own_setting or bool(override_model),
    )


def pin_tip_model(settings: RuntimeSettings, recorded: TipModelRecord | None) -> RuntimeSettings:
    """Issue #1350: a run that has started keeps its model. Once the run has a `tip_model` record (also one of mode `off`),
    its mode replaces the live setting, so turning the tip on or off between two Coder steps changes nothing."""
    if recorded is None or settings.tip_model == recorded.mode:
        return settings
    return settings.model_copy(update={"tip_model": recorded.mode})


def has_coder_node(project: Project, graph: Any) -> bool:
    """Issue #1382: a normal run's workflow has a Coder node (a research or a single-agent workflow does not)."""
    for n in graph.nodes:
        if isinstance(n, AgentNode) and resolve_role(n, graph, load_agent_meta(project, n.agent) if n.agent else None) == "coder":
            return True
    return False


def in_boosted_group(number: int) -> bool:
    """Issue #1382: the Planner's half of the tickets. `(number // 2) % 2 == 1` is 2, 3, 6, 7, 10, 11 ...: each half holds as
    many even as odd numbers, so it never lines up with the Coder's even/odd split (#1308, #1350)."""
    return (number // 2) % 2 == 1


def decide_planner_boost(
    mode: str, number: int, model: str, effort: str | None,
) -> tuple[str, str | None, PlannerBoostRecord | None]:
    """Issue #1382: the Planner's (model id, effort, record) with the stronger Planner setting, in this one place. `model`
    and `effort` are what the node, the agent file and the repo default give. Off: unchanged, no record. On, or Compare
    for the boosted half: Opus at `high`, each raised on its own and never lowered. A configured model that is not Sonnet
    or Haiku (Opus, Fable, a custom id) or an effort of high or more is the owner's own setting: the other dimension is
    still raised in the boosted half, but the run is left out of the comparison (group `own_setting`)."""
    if mode not in ("on", "compare"):
        return model, effort, None
    own = family_of(model) not in ("sonnet", "haiku") or effort in HIGH_EFFORTS
    boosted = mode == "on" or in_boosted_group(number)
    new_model, new_effort = model, effort
    if boosted:
        if family_of(model) in ("sonnet", "haiku"):
            new_model = FAMILY_IDS["opus"]
        if effort not in HIGH_EFFORTS:
            new_effort = "high"
    group = "own_setting" if own else "boosted" if boosted else "stays"
    base = f"{family(model)} · {effort or 'default'}"
    if own:
        reason = "your setting" if not boosted or (new_model, new_effort) == (model, effort) else f"raised to {family(new_model)} · {new_effort}"
    elif boosted:
        reason = f"raised to {family(new_model)} · {new_effort}"
    else:
        reason = f"compare: stays on {base}"
    return new_model, new_effort, PlannerBoostRecord(
        mode=mode, group=group, from_=ModelEffort(model=model, effort=effort),  # type: ignore[arg-type]
        to=ModelEffort(model=new_model, effort=new_effort), reason=reason,
    )


def pin_planner_boost(
    live: str, own: PlannerBoostRecord | None, ran_without: bool, earlier: PlannerBoostRecord | None,
) -> str:
    """Issue #1382: the mode a Planner step uses, so a retry, a re-plan and a restart keep the ticket's group when the setting
    changes: the run's own record, else `off` when an earlier Planner step of the run ran without one, else the record of
    the ticket's newest earlier run that has one, else the live setting."""
    if own is not None:
        return own.mode
    if ran_without:
        return "off"
    return earlier.mode if earlier is not None else live


def resolve_coder_decision(
    node_model: str | None, node_effort: str | None, meta: AgentMeta | None, settings: RuntimeSettings,
    override_model: str | None = None, override_effort: str | None = None,
    tip: CoderTip | None = None, number: int = 0,
) -> tuple[str, str | None, TipEffortRecord | None, TipModelRecord | None]:
    """The Coder's (model id, effort, effort record, model record): override > the Planner's tip (#1308 the effort, #1350
    the model) > workflow node > agent file > repo default, each on its own. The model is decided first, so the effort
    is the one of the model that runs. Both tips on Compare at once is refused when saved; a leftover config keeps the
    effort's comparison and leaves the model alone."""
    configured_model = node_model or (meta.model if meta else None) or settings.default_model
    mode = "off" if settings.tip_model == "compare" and settings.tip_effort == "compare" else settings.tip_model
    own = bool(override_model or override_effort)
    model, model_record = decide_tip_model(tip, mode, number, configured_model, model_id(override_model), own)
    configured = resolve_effort(node_effort, meta, settings.default_effort, model)
    effort, record = decide_tip_effort(tip, settings.tip_effort, number, configured, override_effort, own)
    return model, effort, record, model_record


def resolve_coder(
    node_model: str | None, node_effort: str | None, meta: AgentMeta | None, settings: RuntimeSettings,
    override_model: str | None = None, override_effort: str | None = None,
    tip: CoderTip | None = None, number: int = 0,
) -> tuple[str, str | None]:
    model, effort, _, _ = resolve_coder_decision(
        node_model, node_effort, meta, settings, override_model, override_effort, tip, number,
    )
    return model, effort


def tip_of_run(project: Project, ticket: str | int, seq: int) -> CoderTip | None:
    """The Planner's tip stored in a run's `run.json`; None when there is none or the file is unreadable."""
    try:
        data = json.loads(RuntimePaths(project).run_json(str(ticket), seq).read_text(encoding="utf-8"))
        raw = data.get("coder_tip")
        return CoderTip.model_validate(raw) if raw else None
    except (OSError, ValueError):
        return None


def tip_of_ticket(engine: Engine, project: Project, number: int, seq: int | None = None) -> CoderTip | None:
    """The tip of the ticket's run `seq`, or of its latest run (no new column: the tip already lives in `run.json`)."""
    if seq is None:
        with Session(engine) as s:
            latest = s.exec(select(RunRow).where(RunRow.ticket == str(number)).order_by(col(RunRow.seq).desc())).first()
        if latest is None:
            return None
        seq = latest.seq
    return tip_of_run(project, number, seq)


def resolve_for_ticket(
    engine: Engine, number: int, node_model: str | None, node_effort: str | None, meta: AgentMeta | None,
    settings: RuntimeSettings, tip: CoderTip | None = None,
) -> tuple[str, str | None]:
    return resolve_for_ticket_decision(engine, number, node_model, node_effort, meta, settings, tip)[:2]


def resolve_for_ticket_decision(
    engine: Engine, number: int, node_model: str | None, node_effort: str | None, meta: AgentMeta | None,
    settings: RuntimeSettings, tip: CoderTip | None = None,
) -> tuple[str, str | None, TipEffortRecord | None, TipModelRecord | None]:
    fam, effort = get_ticket(engine, number)
    return resolve_coder_decision(node_model, node_effort, meta, settings, fam, effort, tip, number)


def default_for(
    project: Project, workflow_id: str | None, workflows: Any, settings: RuntimeSettings,
    tip: CoderTip | None = None, number: int = 0,
) -> tuple[str, str | None]:
    """What Default resolves to: the workflow's first Coder node, then its agent file, then the repo default (and the tip)."""
    node, meta = None, None
    try:
        version = workflows.active(workflow_id) if workflow_id else None
    except Exception:  # noqa: BLE001 - a missing or unreadable workflow just means "repo default"
        version = None
    if version is not None:
        for n in version.graph.nodes:
            if not isinstance(n, AgentNode):
                continue
            m = load_agent_meta(project, n.agent) if n.agent else None
            if resolve_role(n, version.graph, m) == "coder":
                node, meta = n, m
                break
    return resolve_coder(
        node.model if node else None, node.effort if node else None, meta, settings, tip=tip, number=number,
    )


def current_pair(engine: Engine, project: Project, workflows: Any, number: int) -> ModelEffort | None:
    """What the next Coder step of the ticket runs with, as (family name or raw id, effort); None: unknown issue."""
    with Session(engine) as s:
        row = s.get(IssueRow, number)
    if row is None:
        return None
    settings = load_settings(project)
    tip = tip_of_ticket(engine, project, number) if (settings.tip_effort != "off" or settings.tip_model != "off") else None
    d_model, d_effort = default_for(project, row.workflow_id, workflows, settings, tip, number)
    fam, effort = get_ticket(engine, number)
    return ModelEffort(model=fam or family(d_model) or d_model, effort=effort or d_effort)


def apply_owner_choice(
    engine: Engine, project: Project, workflows: Any, number: int, model: str | None, effort: str | None,
) -> ModelChange | None:
    """A person's "send back with this model": set the ticket's override and queue a pending `owner` change, so the
    next Coder step and its fix rounds run with it. None (nothing changed) when no model or effort is given, or the
    pair is the one the ticket already runs with. A missing model or effort keeps the ticket's current value."""
    if model is None and effort is None:
        return None
    if model is not None and model not in FAMILY_IDS:
        raise ValueError(f"unknown model {model!r}")
    if effort is not None and effort not in EFFORTS:
        raise ValueError(f"unknown effort {effort!r}")
    before = current_pair(engine, project, workflows, number)
    if before is None:
        return None
    own_model, own_effort = get_ticket(engine, number)
    new_model, new_effort = model or own_model, effort or own_effort
    set_ticket(engine, number, new_model, new_effort)
    after = current_pair(engine, project, workflows, number)
    assert after is not None
    if (before.model, before.effort) == (after.model, after.effort):
        return None
    return add_pending(engine, number, before, after, by="owner")


# ---- the pending changes (recorded in run.json at the next Coder step) --------------------------------------------


def _pending_key(number: int) -> str:
    return f"{PENDING_PREFIX}{number}"


def add_pending(engine: Engine, number: int, before: ModelEffort, after: ModelEffort, by: str = "owner") -> ModelChange:
    change = ModelChange(at=iso(datetime.now(timezone.utc)), by=by, from_=before, to=after)
    items = get_setting(engine, _pending_key(number), []) or []
    items.append(change.model_dump(mode="json"))
    set_setting(engine, _pending_key(number), items)
    return change


def take_pending(engine: Engine, number: int) -> list[ModelChange]:
    items = get_setting(engine, _pending_key(number), []) or []
    if not items:
        return []
    set_setting(engine, _pending_key(number), [])
    out: list[ModelChange] = []
    for raw in items:
        try:
            out.append(ModelChange.model_validate(raw))
        except ValueError:
            log.warning("model change of #%s dropped: unreadable", number)
    return out


def followed_tip(to: ModelEffort, tip: Any) -> bool | None:
    """Did the owner pick the Planner's tip (None: there is no tip)."""
    if tip is None:
        return None
    return family(to.model) == tip.model and to.effort == tip.effort


# ---- the price estimate -------------------------------------------------------------------------------------------


def _samples(paths: RuntimePaths) -> list[tuple[str, str, str | None, float]]:
    """(started_at, model id, effort, cost) of every priced Coder step of this repo's runs of a known family. Kept per
    full model id, so a 5.5 and a 5.6 run are never averaged together (#1349)."""
    out: list[tuple[str, str, str | None, float]] = []
    for path in paths.root.glob("*/runs/*/run.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for s in data.get("steps") or []:
            if not isinstance(s, dict) or s.get("role") != "coder":
                continue
            model, cost = str(s.get("model") or ""), s.get("cost_usd")
            if family(model) not in PRICE_RATIO or not isinstance(cost, (int, float)) or cost <= 0:
                continue
            out.append((str(s.get("started_at") or ""), model, s.get("effort"), float(cost)))
    out.sort(key=lambda x: x[0])
    return out


def _avg(values: list[float]) -> float:
    return round(sum(values) / len(values), 2)


def estimate(paths: RuntimePaths, before: tuple[str, str | None], after: tuple[str, str | None]) -> ModelEstimate:
    """Coder cost per round for two (model, effort) settings: the average of the last 30 Coder steps of the same model
    id and effort; with fewer than 5 samples for one, the repo's Coder cost normalised to Sonnet and scaled by the price
    ratio of the list of models (Opus is 2x Sonnet). The result says which model each number belongs to."""
    rows = _samples(paths)
    fb, fa = family(before[0]) or "", family(after[0]) or ""
    base = [c / PRICE_RATIO[family(m) or ""] for _, m, _, c in rows[-WINDOW:]]

    def one(model: str, fam: str, effort: str | None) -> tuple[float | None, int, bool]:
        mine = [c for _, m, e, c in rows if m == model and e == effort][-WINDOW:]
        if len(mine) >= MIN_SAMPLES:
            return _avg(mine), len(mine), True
        if base and fam in PRICE_RATIO:
            return round(_avg(base) * PRICE_RATIO[fam], 2), len(mine), False
        return None, len(mine), False

    a, na, ha = one(before[0], fb, before[1])
    b, nb, hb = one(after[0], fa, after[1])
    return ModelEstimate(
        from_usd=a, to_usd=b, basis="history" if ha and hb else "price_ratio", from_samples=na, to_samples=nb,
        cheaper=_cost_rank(fa, after[1]) < _cost_rank(fb, before[1]) if a is None or b is None else b < a,
        from_model=before[0] or None, to_model=after[0] or None,
    )


def _cost_rank(fam: str, effort: str | None) -> float:
    return PRICE_RATIO.get(fam, 1.0) * 10 + (EFFORTS.index(effort) if effort in EFFORTS else 1)


def estimate_pair(paths: RuntimePaths, before: ModelEffort, after: ModelEffort) -> ModelEstimate:
    """`estimate` for two pairs given as (family name or raw id, effort): the numbers of `GET /issues/{n}/model/estimate`."""
    return estimate(
        paths, (model_id(before.model) or before.model or "", before.effort), (model_id(after.model) or after.model or "", after.effort),
    )
