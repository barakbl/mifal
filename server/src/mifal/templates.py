"""Workflow templates (`seeds/templates/<type>.yaml`): the starting graph of a workflow type."""

from __future__ import annotations

import re
from importlib import resources
from importlib.resources.abc import Traversable
from typing import Any

from mifal import yamlio

from .agents import InvalidAgentFile, safe_agent_path
from .config import Project
from .schemas import AgentNode, CheckNode, Position, WorkflowEdge, WorkflowGraph, WorkflowTemplateInfo

_ROOT = ("seeds", "templates")
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


def _root() -> Traversable:
    root = resources.files("mifal")
    for part in _ROOT:
        root = root / part
    return root


def template_ids() -> list[str]:
    """Type ids that have a packaged template."""
    return sorted(d.name for d in _root().iterdir() if d.is_dir() and _template_files(d.name))


def _template_files(type_id: str) -> list[Traversable]:
    d = _root() / type_id
    if not _SLUG_RE.match(type_id) or not d.is_dir():
        return []
    return [f for f in d.iterdir() if f.is_file() and f.name.endswith(".yaml") and _SLUG_RE.match(f.name[:-5])]


def _parse(f: Traversable) -> dict[str, Any]:
    return yamlio.load(f.read_text(encoding="utf-8")) or {}


def _entries(type_id: str) -> list[tuple[str, dict[str, Any]]]:
    """(template id, parsed yaml) sorted by (order, name, id)."""
    items = [(f.name[:-5], _parse(f)) for f in _template_files(type_id)]
    return sorted(items, key=lambda t: (int(t[1].get("order", 100)), str(t[1].get("name", t[0])).lower(), t[0]))


def _graph(data: dict[str, Any], check_ids: dict[str, int] | None) -> WorkflowGraph:
    nodes = []
    for node in data.get("nodes", []):
        node = dict(node)
        if node.get("type") == "check":
            ref = node.pop("check", None)
            node["check_id"] = (check_ids or {}).get(ref) if ref else None
        nodes.append(node)
    return WorkflowGraph.model_validate({
        "schema_version": data.get("schema_version", 1), "nodes": nodes, "edges": data.get("edges", []),
    })


def template_count(type_id: str) -> int:
    return len(_template_files(type_id))


def has_template(type_id: str) -> bool:
    return template_count(type_id) > 0


def list_templates(type_id: str | None = None) -> list[WorkflowTemplateInfo]:
    """Packaged templates sorted by (type, order, name); check nodes have `check_id` null."""
    out: list[WorkflowTemplateInfo] = []
    for tid in [type_id] if type_id is not None else template_ids():
        for template_id, data in _entries(tid):
            graph = _graph(data, None)
            out.append(WorkflowTemplateInfo(
                type=tid, id=template_id, name=str(data.get("name", template_id)),
                description=str(data.get("description", "")), order=int(data.get("order", 100)),
                node_count=len(graph.nodes), graph=graph,
            ))
    return out


class UnknownTemplate(LookupError):
    def __init__(self, type_id: str, template_id: str) -> None:
        super().__init__(f"workflow type {type_id!r} has no template {template_id!r}")
        self.type_id = type_id
        self.template_id = template_id


def load_template(type_id: str, check_ids: dict[str, int], template_id: str | None = None) -> WorkflowGraph | None:
    """The template graph (None = the type's first by order), `check: <path>` resolved through `check_ids`
    (path -> id). None when the type has no template at all; `UnknownTemplate` for an unknown `template_id`."""
    entries = _entries(type_id)
    if not entries:
        return None
    if template_id is None:
        return _graph(entries[0][1], check_ids)
    for tid, data in entries:
        if tid == template_id:
            return _graph(data, check_ids)
    raise UnknownTemplate(type_id, template_id)


def ensure_template_files(project: Project, graph: WorkflowGraph) -> list[str]:
    """Write the seed agent files `graph` references that are missing from .mifal/agents (never overwrites)."""
    seeds = resources.files("mifal") / "seeds" / "agents"
    wanted = sorted({n.agent for n in graph.nodes if n.type in ("agent", "research") and n.agent})  # type: ignore[union-attr]
    written: list[str] = []
    for name in wanted:
        src = seeds / name
        try:
            dest = safe_agent_path(project, name)
        except InvalidAgentFile:
            continue
        if dest.exists() or not src.is_file():
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        written.append(name)
    return written


# The Tests node (`n_tests`) runs only the guard tests, or is skipped, at runtime when the repo sets `tests_in: ci` (#838,
# #849); the GitHub CI node (`n_ci`) still waits (#854). The stored graph is not edited, so a `local` repo keeps the same workflow.
CI_NODE_ID = "n_ci"


def add_ci_node(graph: WorkflowGraph) -> WorkflowGraph | None:
    """The graph with the "GitHub CI" step of the dev template (#393): Run tests --pass--> GitHub CI (next to the
    reviewers), --pass--> the join, --fail--> the Coder. None when nothing changes: the graph has a CI step already, or
    it does not have the dev template's `n_tests`, `n_join` and `n_code` (a hand-made graph is left alone)."""
    ids = {n.id: n for n in graph.nodes}
    if any(isinstance(n, CheckNode) and n.check_kind == "ci" for n in graph.nodes) or CI_NODE_ID in ids:
        return None
    tests, join, code = ids.get("n_tests"), ids.get("n_join"), ids.get("n_code")
    if not (isinstance(tests, CheckNode) and join is not None and join.type == "join" and code is not None):
        return None
    if not any(e.source == "n_tests" and e.outcome == "pass" and e.target != "n_join" for e in graph.edges):
        return None  # no reviewers fan out from Run tests: nothing to run next to
    col = tests.position.x + 448  # the reviewers' column: one further right when the Contract tests step sits before it
    while any(isinstance(n, CheckNode) and n.check_kind in ("contract", "net") and n.position.x == col for n in graph.nodes):
        col += 448  # the Contract tests and Safety net check steps sit before the reviewers
    below = max((n.position.y for n in graph.nodes if n.type == "agent" and n.position.x == col), default=None)
    y = (below + 192) if below is not None else tests.position.y + 880
    out = graph.model_copy(deep=True)
    out.nodes.append(CheckNode(
        id=CI_NODE_ID, type="check", name="GitHub CI", position=Position(x=col, y=y), check_kind="ci",
    ))
    taken = {e.id for e in out.edges}
    for edge_id, src, dst, outcome, label, retries in (
        ("e_tests_ci", "n_tests", CI_NODE_ID, "pass", None, None),
        ("e_ci_join", CI_NODE_ID, "n_join", "pass", None, None),
        ("e_ci_code", CI_NODE_ID, "n_code", "fail", "mifal:fixing", 3),
    ):
        if edge_id not in taken:
            out.edges.append(WorkflowEdge(id=edge_id, source=src, target=dst, outcome=outcome, label=label, max_retries=retries))
    return out


SPEC_NODE_ID = "n_rev_spec"
SPEC_AGENT_FILE = "agent-spec.md"


def add_spec_node(graph: WorkflowGraph) -> WorkflowGraph | None:
    """The graph with the "Spec review" step of the dev template (#606, #940): Run tests --pass--> Spec review --done-->
    the join. None when nothing changes: the graph has the step already, or it does not have the dev template's `n_tests`
    and `n_join` (a hand-made graph is left alone)."""
    from .runtime.spec_review import has_spec_review

    ids = {n.id: n for n in graph.nodes}
    if has_spec_review(graph) or SPEC_NODE_ID in ids:
        return None
    tests, join = ids.get("n_tests"), ids.get("n_join")
    if not (isinstance(tests, CheckNode) and join is not None and join.type == "join"):
        return None
    col = tests.position.x + 448
    while any(isinstance(n, CheckNode) and n.check_kind in ("contract", "net") and n.position.x == col for n in graph.nodes):
        col += 448
    below = max((n.position.y for n in graph.nodes if n.type == "agent" and n.position.x == col), default=None)
    y = (below + 192) if below is not None else tests.position.y + 880
    out = graph.model_copy(deep=True)
    out.nodes.append(AgentNode(
        id=SPEC_NODE_ID, type="agent", name="Spec review", position=Position(x=col, y=y), agent=SPEC_AGENT_FILE, model=None,
    ))
    taken = {e.id for e in out.edges}
    for edge_id, src, dst, outcome in (
        ("e_tests_rev_spec", "n_tests", SPEC_NODE_ID, "pass"),
        ("e_rev_spec_join", SPEC_NODE_ID, "n_join", "done"),
    ):
        if edge_id not in taken:
            out.edges.append(WorkflowEdge(id=edge_id, source=src, target=dst, outcome=outcome, label=None, max_retries=None))
    return out


CONTRACT_NODE_ID = "n_contract"


def add_contract_node(graph: WorkflowGraph) -> WorkflowGraph | None:
    """The graph with the "Contract tests" step of the dev template (#624): Run tests --pass--> Contract tests --pass-->
    the reviewers, --fail--> the Coder. Everything right of Run tests moves one layer right. None when nothing changes:
    the graph has the step already, or it does not have the dev template's `n_tests`, `n_join` and `n_code` with reviewers
    after Run tests (a hand-made graph is left alone)."""
    ids = {n.id: n for n in graph.nodes}
    if any(isinstance(n, CheckNode) and n.check_kind == "contract" for n in graph.nodes) or CONTRACT_NODE_ID in ids:
        return None
    tests, join, code = ids.get("n_tests"), ids.get("n_join"), ids.get("n_code")
    if not (isinstance(tests, CheckNode) and join is not None and join.type == "join" and code is not None):
        return None

    def reviewer_edge(e: WorkflowEdge) -> bool:
        target = ids.get(e.target)
        return e.source == "n_tests" and e.outcome == "pass" and target is not None and target.type == "agent"

    if not any(reviewer_edge(e) for e in graph.edges):
        return None
    out = graph.model_copy(deep=True)
    for n in out.nodes:
        if n.position.x > tests.position.x:
            n.position = Position(x=n.position.x + 448, y=n.position.y)
    out.nodes.append(CheckNode(
        id=CONTRACT_NODE_ID, type="check", name="Contract tests",
        position=Position(x=tests.position.x + 448, y=tests.position.y), check_kind="contract",
    ))
    for e in out.edges:
        if reviewer_edge(e):
            e.source = CONTRACT_NODE_ID
    taken = {e.id for e in out.edges}
    for edge_id, src, dst, outcome, label, retries in (
        ("e_tests_contract", "n_tests", CONTRACT_NODE_ID, "pass", None, None),
        ("e_contract_code", CONTRACT_NODE_ID, "n_code", "fail", "mifal:fixing", 3),
    ):
        if edge_id not in taken:
            out.edges.append(WorkflowEdge(id=edge_id, source=src, target=dst, outcome=outcome, label=label, max_retries=retries))
    return out


NET_FIRST_NODE_ID = "n_net_first"
NET_NODE_ID = "n_net"


def add_net_nodes(graph: WorkflowGraph) -> WorkflowGraph | None:
    """The graph with the two safety net steps of the dev template (#693): "Net first" between the Planner and the Coder
    (a refactor ticket gets its area net before the Coder starts, else the person is asked), and "Safety net check" after Contract tests (--pass--> the
    reviewers, --fail--> the Coder). Everything right of the new step moves one layer right. None when nothing changes: the
    graph has the steps already, or it does not have the dev template's `n_plan` --done--> `n_code` and a Contract tests step
    in front of the reviewers (a hand-made graph is left alone)."""
    ids = {n.id: n for n in graph.nodes}
    if any(isinstance(n, CheckNode) and n.check_kind in ("net", "net_first") for n in graph.nodes):
        return None
    if NET_NODE_ID in ids or NET_FIRST_NODE_ID in ids:
        return None
    plan, code = ids.get("n_plan"), ids.get("n_code")
    contract = next((n for n in graph.nodes if isinstance(n, CheckNode) and n.check_kind == "contract"), None)
    plan_edge = next((e for e in graph.edges if e.source == "n_plan" and e.target == "n_code" and e.outcome == "done"), None)
    if plan is None or code is None or contract is None or plan_edge is None or "n_ask" not in ids:
        return None

    def reviewer_edge(e: WorkflowEdge) -> bool:
        target = ids.get(e.target)
        return e.source == contract.id and e.outcome == "pass" and target is not None and target.type == "agent"

    if not any(reviewer_edge(e) for e in graph.edges):
        return None
    out = graph.model_copy(deep=True)
    first_x, net_x = code.position.x, contract.position.x
    for n in out.nodes:
        if n.position.x >= first_x:
            n.position = Position(x=n.position.x + 448, y=n.position.y)
    net_x += 448
    for n in out.nodes:
        if n.position.x > net_x:
            n.position = Position(x=n.position.x + 448, y=n.position.y)
    out.nodes.append(CheckNode(
        id=NET_FIRST_NODE_ID, type="check", name="Net first", position=Position(x=first_x, y=code.position.y), check_kind="net_first",
    ))
    out.nodes.append(CheckNode(
        id=NET_NODE_ID, type="check", name="Safety net check", position=Position(x=net_x + 448, y=contract.position.y), check_kind="net",
    ))
    for e in out.edges:
        if e.id == plan_edge.id:
            e.target = NET_FIRST_NODE_ID
        elif reviewer_edge(e):
            e.source = NET_NODE_ID
    taken = {e.id for e in out.edges}
    for edge_id, src, dst, outcome, label, retries in (
        ("e_net_first_code", NET_FIRST_NODE_ID, "n_code", "pass", "mifal:coding", None),
        ("e_net_first_ask", NET_FIRST_NODE_ID, "n_ask", "fail", None, None),
        ("e_contract_net", contract.id, NET_NODE_ID, "pass", None, None),
        ("e_net_code", NET_NODE_ID, "n_code", "fail", "mifal:fixing", 3),
    ):
        if edge_id not in taken:
            out.edges.append(WorkflowEdge(id=edge_id, source=src, target=dst, outcome=outcome, label=label, max_retries=retries))
    return out
