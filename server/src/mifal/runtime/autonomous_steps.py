"""Where a workflow step runs in an autonomous umbrella (#1526; docs/autonomous-umbrella.md, "Work tickets").

Every reviewer and check step has a place: `ticket` (it runs in each work ticket) or `gate` (it is skipped there, with
"At the gate", and waits for the umbrella's gate). The node's own `in_autonomous` wins; empty means the default of the
step:

| Step | Default |
|---|---|
| lint, types, build, tests; Code, Security and Migration review; any other reviewer | ticket |
| UI, UX, Docs and Spec review; `ci`; `contract` | gate |

The web editor has the same table (`web/src/features/editor/lib/autonomous.ts`): change both together.
Pure apart from reading the agent files for `kept_for_gate`."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from ..agents import InvalidAgentFile, load_agent_meta
from ..schemas import AgentNode, CheckNode
from . import review_panel, spec_review
from .roles import resolve_role

if TYPE_CHECKING:
    from ..config import Project

Place = Literal["ticket", "gate"]

#: what a skipped step says in its summary
AT_THE_GATE = "At the gate"
#: reviewers whose default place is the gate (panel names of `review_panel`); the Spec review is told apart by its file
GATE_PANELS = frozenset({"ui", "ux", "ui-ux", "docs"})
#: check kinds whose default place is the gate
GATE_CHECKS = frozenset({"ci", "contract"})


def default_place(node: Any, role: str | None) -> Place:
    """The place of a step with no setting of its own."""
    if isinstance(node, CheckNode):
        return "gate" if node.check_kind in GATE_CHECKS else "ticket"
    if isinstance(node, AgentNode) and role == "reviewer":
        if review_panel.panel_name(node.agent) in GATE_PANELS or spec_review.is_spec_agent(node.agent):
            return "gate"
    return "ticket"


def place_of(node: Any, role: str | None = None) -> Place:
    """Where `node` runs in an autonomous umbrella. Only reviewers and checks have a place: any other step (a Coder, a
    Planner, a join) always runs in the ticket, whatever its setting says."""
    if isinstance(node, CheckNode):
        return node.in_autonomous or default_place(node, role)
    if isinstance(node, AgentNode) and role == "reviewer":
        return node.in_autonomous or default_place(node, role)
    return "ticket"


def kept_for_gate(project: "Project", graph: Any) -> list[Any]:
    """The steps of a workflow graph that a work ticket skips and the gate has to cover, in graph order."""
    kept: list[Any] = []
    for node in graph.nodes:
        role: str | None = None
        if isinstance(node, AgentNode):
            try:
                meta = load_agent_meta(project, node.agent) if node.agent else None
            except InvalidAgentFile:  # a bad file name: no meta, the node's own words decide
                meta = None
            role = resolve_role(node, graph, meta)
        if place_of(node, role) == "gate" and isinstance(node, (AgentNode, CheckNode)):
            kept.append(node)
    return kept
