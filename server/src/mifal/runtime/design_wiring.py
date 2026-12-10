"""The flow map of a design ticket in the briefs (#531): which transitions this ticket owns, whether the plan lists an
e2e test for each, and the map the reviewers check the wiring against. Pure functions; a missing file is `[]`."""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from ..design_flows import FLOWS_JSON, flow_title, flows_of
from ..schemas.studio import Flow

log = logging.getLogger("mifal.design_wiring")

_OWNED_RE = re.compile(r"<!-- mifal:flow (\w+) -->")
PLAN_GAPS_HEADING = "## Plan gaps"
_GAPS_RE = re.compile(r"\n*## Plan gaps\n.*?(?=\n## |\Z)", re.S)


def owned_flow_ids(body: str) -> list[str]:
    """The transition ids the ticket body marks as owned (`<!-- mifal:flow <id> -->`), in order, once each."""
    return list(dict.fromkeys(_OWNED_RE.findall(body or "")))


def load_map(worktree: Path, ref: str) -> list[Flow]:
    """`docs/design/<ref>/flows.json` of the worktree; `[]` when it is missing or unreadable."""
    path = worktree / "docs" / "design" / ref / FLOWS_JSON
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if isinstance(data, list):
        data = {"flows": data}
    return flows_of(data) if isinstance(data, dict) else []


def render_map(flows: list[Flow], owned_ids: list[str]) -> str:
    """One line per transition; the ticket's own come first, marked `[OWNED]`."""
    owned = [f for f in flows if f.id in owned_ids]
    rest = [f for f in flows if f.id not in owned_ids]
    lines = [f"- [OWNED] {flow_title(f)} · id {f.id} · element `{f.from_.element.selector}` ◀ this ticket" for f in owned]
    lines += [f"- {flow_title(f)} · id {f.id}" for f in rest]
    return "\n".join(lines)


def _tests_text(plan_md: str) -> str:
    m = re.search(r"^##+ *Tests?\b.*?(?=^## |\Z)", plan_md or "", re.S | re.M | re.I)
    return m.group(0) if m else ""


def plan_gaps(plan_md: str, owned: list[Flow]) -> list[Flow]:
    """The owned transitions the plan's Tests section names neither by id nor by title."""
    text = _tests_text(_GAPS_RE.sub("", plan_md or ""))
    return [f for f in owned if f.id not in text and flow_title(f) not in text]


def with_plan_gaps(plan_md: str, gaps: list[Flow], extra: list[str] | None = None) -> str:
    """The plan with a `## Plan gaps` section naming each transition without an e2e test (an earlier one is replaced);
    `extra` are more ready-made gap lines (a screenshot requirement without a state test, #606)."""
    base = _GAPS_RE.sub("", plan_md or "").rstrip()
    lines = [f"- No e2e test planned for: {flow_title(f)} (id {f.id})" for f in gaps] + list(extra or [])
    if not lines:
        return base
    return f"{base}\n\n{PLAN_GAPS_HEADING}\n\n" + "\n".join(lines) + "\n"
