"""Workflow graph analysis: validation, flow ordering and parallel groups.

`validate_graph` ports `web/src/features/editor/model/validation.ts` (same rule codes) and adds the
runtime-only rules needed before a workflow version may be activated (docs/phase2.md §2).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable
from pathlib import Path

import yaml
from mifal import yamlio
from pydantic import ValidationError
from sqlalchemy import Engine
from sqlmodel import Session

from . import agents as agents_mod
from . import checks as checks_mod
from .config import Project
from .schemas import (
    NODE_OUTCOMES,
    AgentRole,
    CheckSummary,
    ValidationIssue,
    WorkflowGraph,
    WorkflowNode,
)
from .workflows import WorkflowInvalid


def _label(node: WorkflowNode) -> str:
    return node.name.strip() or "Unnamed"


def _adjacency(graph: WorkflowGraph) -> dict[str, list[str]]:
    adj: dict[str, list[str]] = defaultdict(list)
    for e in graph.edges:
        adj[e.source].append(e.target)
    return adj


def reachable_from(graph: WorkflowGraph, start_ids: Iterable[str]) -> set[str]:
    """Nodes reachable from `start_ids` following any edge (cycles are fine)."""
    adj = _adjacency(graph)
    seen: set[str] = set()
    stack = list(start_ids)
    while stack:
        nid = stack.pop()
        if nid in seen:
            continue
        seen.add(nid)
        stack.extend(t for t in adj.get(nid, []) if t not in seen)
    return seen


def validate_graph(
    graph: WorkflowGraph,
    checks: Collection[CheckSummary] | None = None,
    agents: Collection[str] | None = None,
    agent_roles: dict[str, AgentRole | None] | None = None,
) -> list[ValidationIssue]:
    """All editor rules plus: agent files exist, `feedback_target` is an agent/check node.

    `checks` / `agents` = the registered checks and agent file names; when omitted, existence is not verified.
    `agent_roles` = agent file -> its frontmatter role (None = no role); when omitted, the role rules are skipped.
    """
    issues: list[ValidationIssue] = []
    node_by_id = {n.id: n for n in graph.nodes}

    def push(severity: str, code: str, message: str, node_id: str | None = None, edge_id: str | None = None) -> None:
        issues.append(
            ValidationIssue(severity=severity, code=code, message=message, node_id=node_id, edge_id=edge_id)  # type: ignore[arg-type]
        )

    # 1. exactly one start
    starts = [n for n in graph.nodes if n.type == "start"]
    if not starts:
        push("error", "no-start", "Add a Start node: every workflow needs exactly one.")
    elif len(starts) > 1:
        for s in starts:
            push("error", "multiple-start", f"A workflow can only have one Start node (found {len(starts)}).", s.id)

    # 2. reachability + end presence (warnings)
    if starts:
        reach = reachable_from(graph, [s.id for s in starts])
        for n in graph.nodes:
            if n.id not in reach and n.type != "prod_verify":  # the After merge section sits outside the flow
                push("warning", "unreachable", f'"{n.name or "Unnamed"}" is not reachable from Start.', n.id)
    if graph.nodes and not any(n.type == "end" for n in graph.nodes):
        push("warning", "no-end", "No End node: issues will never finish.")

    # 2b. Prod verify: one node, settings only (it has no connections)
    prod_nodes = [n for n in graph.nodes if n.type == "prod_verify"]
    if len(prod_nodes) > 1:
        for n in prod_nodes:
            push("error", "multiple-prod-verify", f"A workflow can only have one Prod verify node (found {len(prod_nodes)}).", n.id)

    # 3. names unique + non-empty
    by_name: dict[str, list[WorkflowNode]] = defaultdict(list)
    for n in graph.nodes:
        trimmed = n.name.strip()
        if not trimmed:
            push("error", "empty-name", "Node name cannot be empty.", n.id)
            continue
        by_name[trimmed.lower()].append(n)
    for group in by_name.values():
        if len(group) > 1:
            for n in group:
                push("error", "duplicate-name", f'Name "{n.name.strip()}" is used by {len(group)} nodes. Names must be unique.', n.id)

    # 4. required fields (+ runtime: agent files and checks must exist)
    check_by_id = {c.id: c for c in checks} if checks is not None else None
    agent_set = set(agents) if agents is not None else None
    for n in graph.nodes:
        label = _label(n)
        if n.type == "agent":
            if not n.agent:
                push("error", "agent-missing", f'"{label}" has no agent selected.', n.id)
            elif agent_set is not None and n.agent not in agent_set:
                push("error", "agent-unknown", f'"{label}" uses agent file "{n.agent}", which does not exist.', n.id)
        elif n.type == "research":
            if n.agent and agent_set is not None and n.agent not in agent_set:
                push("error", "agent-unknown", f'"{label}" uses agent file "{n.agent}", which does not exist.', n.id)
        elif n.type == "check":
            if n.check_kind is not None:
                continue  # phase 6: the repo's check of this kind, resolved at step time (no script is not an error)
            if n.check_id is None:
                push("error", "check-missing", f'"{label}" has no check script selected.', n.id)
            elif check_by_id is not None:
                c = check_by_id.get(n.check_id)
                if c is None:
                    push("error", "check-unknown", f'"{label}" points to a check that does not exist.', n.id)
                elif c.missing:
                    push("error", "check-file-missing", f'"{label}" uses a check script whose file is missing.', n.id)

    # 5. runtime: feedback target must be an agent or check node
    for n in starts:
        target = n.feedback_target  # type: ignore[union-attr]
        if target is not None:
            t = node_by_id.get(target)
            if t is None or t.type not in ("agent", "check"):
                push("error", "feedback-target", f'"{_label(n)}": feedback target must be an agent or check node.', n.id)

    # 6 + 7. edges: valid outcomes, duplicate edges, end has no outputs, dangling
    seen_edges: set[tuple[str, str, str]] = set()
    for e in graph.edges:
        src = node_by_id.get(e.source)
        tgt = node_by_id.get(e.target)
        if src is None or tgt is None:
            push("error", "dangling-edge", "Connection points to a node that no longer exists.", edge_id=e.id)
            continue
        if src.type == "prod_verify" or tgt.type == "prod_verify":
            node = src if src.type == "prod_verify" else tgt
            push("error", "prod-verify-edge", f'"{node.name}" is in the After merge section and cannot have connections.', node.id, e.id)
            continue
        if src.type == "end":
            push("error", "end-output", f'End node "{src.name}" cannot have outgoing connections.', src.id, e.id)
            continue
        valid = NODE_OUTCOMES[src.type]
        if e.outcome not in valid:
            push("error", "bad-outcome", f'"{src.name}" cannot emit "{e.outcome}" (valid: {", ".join(valid)}).', edge_id=e.id)
        if src.type == "agent":
            _check_agent_outcome(graph, node_by_id, src, e, agent_roles, push)
        if e.outcome == "research" and tgt.type != "research":
            push("error", "bad-outcome", f'"{src.name}": a "research" connection must lead to a Research node.', src.id, e.id)
        if e.outcome == "ask" and tgt.type != "review":
            push("error", "bad-outcome", f'"{src.name}": an "ask" connection must lead to a User review node.', src.id, e.id)
        if tgt.type == "research" and not (src.type == "agent" and e.outcome == "research"):
            push(
                "warning", "research-input",
                f'"{tgt.name}" is reached without a planner "research" connection, so it gets no questions.', tgt.id, e.id,
            )
        # several edges per outcome = parallel fan-out (allowed); the same source/outcome/target twice is a mistake
        key = (e.source, e.outcome, e.target)
        if key in seen_edges:
            push("error", "duplicate-edge", f'"{src.name}" has two "{e.outcome}" connections to "{tgt.name}".', src.id, e.id)
        else:
            seen_edges.add(key)

    # 8. required outgoing edges
    for n in graph.nodes:
        outs = {e.outcome for e in graph.edges if e.source == n.id}
        label = _label(n)
        if n.type == "join":
            inputs = {e.source for e in graph.edges if e.target == n.id}
            if len(inputs) < 2:
                s = "" if len(inputs) == 1 else "es"
                push("warning", "join-inputs", f'"{label}" joins {len(inputs)} branch{s}; connect at least two parallel branches.', n.id)
        if n.type in ("check", "join"):
            for o in ("pass", "fail"):
                if o not in outs:
                    push("error", "missing-edge", f'"{label}" needs a "{o}" connection.', n.id)
        elif n.type in ("agent", "start", "research") and "done" not in outs:
            push("error", "missing-edge", f'"{label}" needs a "done" connection.', n.id)
        elif n.type in ("review", "studio", "net") and "answered" not in outs:
            push("error", "missing-edge", f'"{label}" needs an "answered" connection.', n.id)

    return issues


def _check_agent_outcome(graph, node_by_id, src, e, agent_roles, push) -> None:  # type: ignore[no-untyped-def]
    """Role rules for an agent's `research` / `ask` / `no_changes` edges (skipped when roles are unknown)."""
    if agent_roles is None or e.outcome not in ("research", "ask", "no_changes", "deep"):
        return
    if not getattr(src, "agent", None) or src.agent not in agent_roles:
        return
    role = agent_roles[src.agent]
    if e.outcome in ("research", "ask", "deep") and role != "planner":
        push("error", "bad-outcome", f'"{src.name}" cannot emit "{e.outcome}": only a planner agent can.', src.id, e.id)
    elif e.outcome == "no_changes":
        to_join = any(
            x.source == src.id and x.outcome == "done" and getattr(node_by_id.get(x.target), "type", None) == "join"
            for x in graph.edges
        )
        if (role is not None and role != "coder") or (role is None and to_join):
            push("error", "bad-outcome", f'"{src.name}" cannot emit "no_changes": only a coder agent can.', src.id, e.id)


def validate_for_activation(project: Project, engine: Engine, graph: WorkflowGraph) -> list[ValidationIssue]:
    """Activation rules (docs/workflows.md §5): the editor rules plus agent files and checks must exist.

    Errors block activation; warnings do not. Used by `PUT …/active`, publish-with-activate and the doctor."""
    with Session(engine) as session:
        registered = [checks_mod.to_summary(c) for c in checks_mod.scan_checks(project, session)]
    agent_files = {a.file for a in agents_mod.list_agents(project)}
    roles = {a.file: a.role for a in agents_mod.list_agents(project)}
    return validate_graph(graph, registered, agent_files, roles)  # type: ignore[arg-type]


def load_graph_file(path: Path) -> WorkflowGraph:
    """A graph from a yaml file: a run snapshot (`workflow.yaml`, or a phase-3 `factory.yaml`). `WorkflowInvalid`."""
    try:
        return WorkflowGraph.model_validate(yamlio.load(path.read_text(encoding="utf-8")))
    except (yaml.YAMLError, ValidationError) as exc:
        raise WorkflowInvalid(f"invalid workflow file {path.name}: {exc}") from exc


# ---------------------------------------------------------------------------------------------
# flow order + parallel groups
# ---------------------------------------------------------------------------------------------


def flow_order(graph: WorkflowGraph) -> list[str]:
    """Node ids reachable from Start in flow order.

    Layers are the longest path from Start ignoring back edges (found by DFS from Start in edge order);
    nodes within a layer are ordered by y position, Research nodes first (a planner's research detour comes before
    the step it plans for, so a card moves Planner → Research → Planner → Coder without jumping right and back).
    Unreachable nodes are not part of the flow.
    """
    start = next((n for n in graph.nodes if n.type == "start"), None)
    if start is None:
        return []
    node_by_id = {n.id: n for n in graph.nodes}
    out: dict[str, list[str]] = defaultdict(list)
    for e in graph.edges:
        if e.source in node_by_id and e.target in node_by_id:
            out[e.source].append(e.target)

    # iterative DFS: collect forward edges, reverse post-order = topological order of the DAG
    state: dict[str, int] = {}  # 1 = on stack, 2 = done
    forward: dict[str, list[str]] = defaultdict(list)
    post: list[str] = []
    stack: list[tuple[str, int]] = [(start.id, 0)]
    state[start.id] = 1
    while stack:
        nid, i = stack.pop()
        targets = out.get(nid, [])
        if i < len(targets):
            stack.append((nid, i + 1))
            t = targets[i]
            if state.get(t) == 1:
                continue  # back edge
            forward[nid].append(t)
            if t not in state:
                state[t] = 1
                stack.append((t, 0))
        else:
            state[nid] = 2
            post.append(nid)

    layer = {nid: 0 for nid in post}
    for nid in reversed(post):
        for t in forward.get(nid, []):
            layer[t] = max(layer[t], layer[nid] + 1)
    order = {nid: i for i, nid in enumerate(n.id for n in graph.nodes)}
    return sorted(
        post,
        key=lambda nid: (layer[nid], node_by_id[nid].type != "research", node_by_id[nid].position.y, order[nid]),
    )


def parallel_groups(graph: WorkflowGraph) -> list[tuple[str, list[str]]]:
    """`(join_id, node_ids)` for nodes started by the same fan-out whose done edges all lead to the same join.

    A fan-out is one source node emitting one outcome along two or more edges. Node ids are ordered by y.
    """
    node_by_id = {n.id: n for n in graph.nodes}
    fan: dict[tuple[str, str], list[str]] = defaultdict(list)
    for e in graph.edges:
        fan[(e.source, e.outcome)].append(e.target)
    done_targets: dict[str, set[str]] = defaultdict(set)
    for e in graph.edges:
        if e.outcome == "done":
            done_targets[e.source].add(e.target)

    groups: list[tuple[str, list[str]]] = []
    claimed: set[str] = set()
    for targets in fan.values():
        if len(targets) < 2:
            continue
        by_join: dict[str, list[str]] = defaultdict(list)
        for t in dict.fromkeys(targets):
            node = node_by_id.get(t)
            outs = done_targets.get(t, set())
            if node is None or node.type != "agent" or len(outs) != 1 or t in claimed:
                continue
            join_id = next(iter(outs))
            join = node_by_id.get(join_id)
            if join is not None and join.type == "join":
                by_join[join_id].append(t)
        for join_id, members in by_join.items():
            if len(members) >= 2:
                members.sort(key=lambda nid: node_by_id[nid].position.y)
                claimed.update(members)
                groups.append((join_id, members))
    return groups
